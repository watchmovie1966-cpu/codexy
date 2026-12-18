//! Focused cross-provider cold-resume integration tests, using real mock HTTP endpoints.

#![allow(clippy::expect_used)]

use anyhow::Result;
use app_test_support::MockResponsesConfig;
use app_test_support::TestAppServer;
use app_test_support::create_fake_rollout;
use app_test_support::create_mock_responses_server_repeating_assistant;
use codex_app_server_protocol::JSONRPCErrorError;
use codex_app_server_protocol::RequestId;
use codex_app_server_protocol::ThreadReadParams;
use codex_app_server_protocol::ThreadReadResponse;
use codex_app_server_protocol::ThreadResumeParams;
use codex_app_server_protocol::ThreadResumeResponse;
use codex_app_server_protocol::ThreadStartParams;
use codex_app_server_protocol::ThreadStartResponse;
use codex_app_server_protocol::TurnStartParams;
use codex_app_server_protocol::UserInput;
use codex_protocol::ThreadId;
use codex_protocol::protocol::EventMsg;
use codex_rollout::RolloutItem;
use codex_rollout::RolloutRecorder;
use pretty_assertions::assert_eq;
use serde_json::json;
use std::path::Path;
use std::path::PathBuf;
use tempfile::TempDir;
use tokio::time::timeout;

#[path = "suite/v2/config_model_provider_requirements_tests.rs"]
mod config_model_provider_requirements;

const DEFAULT_READ_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(60);

fn mock_responses_config(server_uri: &str) -> MockResponsesConfig {
    MockResponsesConfig::new(server_uri).with_model("gpt-5.4")
}

struct RestartedThreadFixture {
    mcp: TestAppServer,
    thread_id: String,
    rollout_file_path: PathBuf,
}

async fn start_materialized_thread_and_restart(
    codex_home: &Path,
    seed_text: &str,
) -> Result<RestartedThreadFixture> {
    let mut first_mcp = TestAppServer::builder()
        .with_codex_home(codex_home)
        .build_initialized()
        .await?;

    let start_id = first_mcp
        .send_thread_start_request_with_auto_env(ThreadStartParams {
            model: Some("gpt-5.4".to_string()),
            ..Default::default()
        })
        .await?;
    let ThreadStartResponse { thread, .. } =
        timeout(DEFAULT_READ_TIMEOUT, first_mcp.read_response(start_id)).await??;

    let materialize_turn_id = first_mcp
        .send_turn_start_request(TurnStartParams {
            thread_id: thread.id.clone(),
            client_user_message_id: None,
            input: vec![UserInput::Text {
                text: seed_text.to_string(),
                text_elements: Vec::new(),
            }],
            ..Default::default()
        })
        .await?;
    timeout(
        DEFAULT_READ_TIMEOUT,
        first_mcp.read_stream_until_response_message(RequestId::Integer(materialize_turn_id)),
    )
    .await??;
    timeout(
        DEFAULT_READ_TIMEOUT,
        first_mcp.read_stream_until_notification_message("turn/completed"),
    )
    .await??;

    let read_id = first_mcp
        .send_thread_read_request(ThreadReadParams {
            thread_id: thread.id.clone(),
            include_turns: false,
        })
        .await?;
    let ThreadReadResponse { thread, .. } =
        timeout(DEFAULT_READ_TIMEOUT, first_mcp.read_response(read_id)).await??;

    let thread_id = thread.id;
    let rollout_file_path = thread
        .path
        .ok_or_else(|| anyhow::anyhow!("thread path missing from thread/start response"))?;

    drop(first_mcp);

    let second_mcp = TestAppServer::builder()
        .with_codex_home(codex_home)
        .build_initialized()
        .await?;

    Ok(RestartedThreadFixture {
        mcp: second_mcp,
        thread_id,
        rollout_file_path: rollout_file_path.to_path_buf(),
    })
}

fn create_saved_gateway_rollout(home: &Path) -> Result<String> {
    create_fake_rollout(
        home,
        "2025-01-05T12-00-00",
        "2025-01-05T12:00:00Z",
        "Saved history",
        Some("old_provider"),
        /*git_info*/ None,
    )
}

#[test_case::test_case(false, false; "missing_definition_config_override")]
#[test_case::test_case(false, true; "missing_definition_typed_override")]
#[test_case::test_case(true, false; "policy_conflict_config_override")]
#[test_case::test_case(true, true; "policy_conflict_typed_override")]
#[tokio::test]
async fn thread_resume_requires_saved_provider_unless_explicitly_switching(
    policy_conflict: bool,
    typed_override: bool,
) -> Result<()> {
    let server = create_mock_responses_server_repeating_assistant("Done").await;
    let home = TempDir::new()?;
    mock_responses_config(&server.uri()).write(home.path())?;
    let thread_id = create_saved_gateway_rollout(home.path())?;
    if policy_conflict {
        let config_path = home.path().join("config.toml");
        let config = std::fs::read_to_string(&config_path)?;
        let server_uri = server.uri();
        std::fs::write(
            config_path,
            format!(
                "{config}\n[model_providers.old_provider]\nname = 'Original provider'\nbase_url = '{server_uri}/v1'\n"
            ),
        )?;
        std::fs::write(
            home.path().join("requirements.toml"),
            "model_provider = 'mock_provider'",
        )?;
    }
    let mut client = TestAppServer::builder()
        .with_codex_home(home.path())
        .build_initialized()
        .await?;
    let expected = if policy_conflict {
        codex_app_server_protocol::ModelProviderError::ModelProviderPolicyConflict {
            model_provider: "old_provider".into(),
            required_model_provider: "mock_provider".into(),
        }
    } else {
        codex_app_server_protocol::ModelProviderError::ModelProviderNotConfigured {
            model_provider: "old_provider".into(),
        }
    };
    // Model and reasoning overrides must not discard the provider being validated.
    for mut params in [
        ThreadResumeParams::default(),
        ThreadResumeParams {
            model: Some("gpt-5.1-codex".into()),
            ..Default::default()
        },
        ThreadResumeParams {
            config: Some(std::collections::HashMap::from([(
                "model".into(),
                json!("gpt-5.1-codex"),
            )])),
            ..Default::default()
        },
        ThreadResumeParams {
            config: Some(std::collections::HashMap::from([(
                "model_reasoning_effort".into(),
                json!("high"),
            )])),
            ..Default::default()
        },
    ] {
        params.thread_id = thread_id.clone();
        let id = client.send_thread_resume_request(params).await?;
        let error = client
            .read_stream_until_error_message(RequestId::Integer(id))
            .await?;
        assert_eq!(
            error.error,
            JSONRPCErrorError {
                code: -32600,
                message: expected.to_string(),
                data: Some(serde_json::to_value(&expected)?),
            }
        );
    }
    assert!(
        server
            .received_requests()
            .await
            .expect("mock server should record received requests")
            .iter()
            .all(|request| !request.url.path().ends_with("/responses"))
    );
    // Failure leaves the history readable and does not create a live session with a new provider.
    let id = client
        .send_raw_request(
            "thread/read",
            Some(json!({"threadId": thread_id, "includeTurns": true})),
        )
        .await?;
    let read: codex_app_server_protocol::ThreadReadResponse = client.read_response(id).await?;
    assert_eq!(read.thread.model_provider, "old_provider");
    // An explicit switch can recover from a removed or now-disallowed source provider.
    // The configured destination still has to satisfy the current managed policy.
    let id = client
        .send_thread_resume_request(ThreadResumeParams {
            thread_id: thread_id.clone(),
            model: Some("gpt-5.1-codex".into()),
            model_provider: typed_override.then(|| "mock_provider".into()),
            config: (!typed_override).then(|| {
                std::collections::HashMap::from([("model_provider".into(), json!("mock_provider"))])
            }),
            ..Default::default()
        })
        .await?;
    let resumed: ThreadResumeResponse = client.read_response(id).await?;
    assert_eq!(resumed.thread.id, thread_id);
    assert_eq!(resumed.model_provider, "mock_provider");
    Ok(())
}

#[test_case::test_case(false; "config_provider_override")]
#[test_case::test_case(true; "typed_provider_override")]
#[tokio::test]
async fn thread_resume_provider_switch_preserves_id_history_and_auth(
    typed_override: bool,
) -> Result<()> {
    let original = create_mock_responses_server_repeating_assistant("Original reply").await;
    let alternate = create_mock_responses_server_repeating_assistant("Alternate reply").await;
    let home = TempDir::new()?;
    mock_responses_config(&original.uri())
        .with_provider_config(
            "experimental_bearer_token = 'test-original-provider-key'\nsupports_websockets = false",
        )
        .with_extra_config(&format!(
            "[model_providers.alternate]\nname = 'Alternate'\nbase_url = '{}/v1'\nwire_api = 'responses'\nexperimental_bearer_token = 'test-alternate-provider-key'\nsupports_websockets = false\nrequest_max_retries = 0\nstream_max_retries = 0\n",
            alternate.uri(),
        ))
        .write(home.path())?;
    let RestartedThreadFixture {
        mut mcp,
        thread_id,
        rollout_file_path,
        ..
    } = start_materialized_thread_and_restart(home.path(), "Remember original-provider history")
        .await?;
    let id = mcp
        .send_thread_resume_request(ThreadResumeParams {
            thread_id: thread_id.clone(),
            model_provider: typed_override.then(|| "alternate".to_owned()),
            config: (!typed_override).then(|| {
                std::collections::HashMap::from([("model_provider".into(), json!("alternate"))])
            }),
            ..Default::default()
        })
        .await?;
    let switched: ThreadResumeResponse = mcp.read_response(id).await?;
    assert_eq!(switched.thread.id, thread_id);
    assert_eq!(switched.model_provider, "alternate");
    assert_eq!(switched.thread.model_provider, "alternate");
    assert_eq!(switched.thread.forked_from_id, None);
    let expected_thread_id = ThreadId::from_string(&thread_id)?;
    let (items, _, _) = RolloutRecorder::load_rollout_items(&rollout_file_path).await?;
    let latest_provider = items.iter().rev().find_map(|item| match item {
        RolloutItem::EventMsg {
            event: EventMsg::ThreadSettingsApplied(event),
            ..
        } if event.thread_id == Some(expected_thread_id) => {
            Some(event.thread_settings.model_provider_id.as_str())
        }
        _ => None,
    });
    assert_eq!(latest_provider, Some("alternate"));
    // A route switch is durable even if the user exits before sending another turn.
    drop(mcp);

    for (destination, prompt) in [
        (None, "Continue after restarting on the alternate provider"),
        (
            Some("mock_provider"),
            "Continue after switching back to the original provider",
        ),
    ] {
        let mut client = TestAppServer::builder()
            .with_codex_home(home.path())
            .build_initialized()
            .await?;
        let id = client
            .send_thread_resume_request(ThreadResumeParams {
                thread_id: thread_id.clone(),
                model_provider: destination.map(str::to_owned),
                model: Some("gpt-5.4".to_owned()),
                ..Default::default()
            })
            .await?;
        let resumed: ThreadResumeResponse = client.read_response(id).await?;
        assert_eq!(resumed.thread.id, thread_id);
        assert_eq!(resumed.model_provider, destination.unwrap_or("alternate"));
        assert_eq!(
            resumed.thread.model_provider,
            destination.unwrap_or("alternate")
        );
        client
            .start_turn_and_wait_for_completion(TurnStartParams {
                thread_id: thread_id.clone(),
                input: vec![UserInput::Text {
                    text: prompt.to_owned(),
                    text_elements: Vec::new(),
                }],
                ..Default::default()
            })
            .await?;
    }
    let original_requests = original
        .received_requests()
        .await
        .expect("original requests");
    let alternate_requests = alternate
        .received_requests()
        .await
        .expect("alternate requests");
    let original_responses: Vec<_> = original_requests
        .iter()
        .filter(|request| request.url.path().ends_with("/responses"))
        .collect();
    let alternate_responses: Vec<_> = alternate_requests
        .iter()
        .filter(|request| request.url.path().ends_with("/responses"))
        .collect();
    assert_eq!(original_responses.len(), 2);
    assert_eq!(alternate_responses.len(), 1);
    for (requests, expected_auth) in [
        (&original_responses, "Bearer test-original-provider-key"),
        (&alternate_responses, "Bearer test-alternate-provider-key"),
    ] {
        for request in requests {
            assert_eq!(
                request
                    .headers
                    .get("authorization")
                    .and_then(|value| value.to_str().ok()),
                Some(expected_auth)
            );
        }
    }
    let alternate_body = alternate_responses[0].body_json::<serde_json::Value>()?;
    assert!(
        alternate_body["input"]
            .to_string()
            .contains("Remember original-provider history")
    );
    let returned_body = original_responses[1].body_json::<serde_json::Value>()?;
    assert!(
        returned_body["input"]
            .to_string()
            .contains("Remember original-provider history")
    );
    assert!(
        returned_body["input"]
            .to_string()
            .contains("Continue after restarting on the alternate provider")
    );
    Ok(())
}

#[test_case::test_case(false; "config_provider_override")]
#[test_case::test_case(true; "typed_provider_override")]
#[tokio::test]
async fn thread_resume_provider_switch_rejects_attached_session(
    typed_override: bool,
) -> Result<()> {
    let original = create_mock_responses_server_repeating_assistant("Original reply").await;
    let alternate = create_mock_responses_server_repeating_assistant("Alternate reply").await;
    let home = TempDir::new()?;
    mock_responses_config(&original.uri())
        .with_extra_config(&format!(
            "[model_providers.alternate]\nname = 'Alternate'\nbase_url = '{}/v1'\n",
            alternate.uri(),
        ))
        .write(home.path())?;
    let RestartedThreadFixture {
        mut mcp, thread_id, ..
    } = start_materialized_thread_and_restart(home.path(), "Original history").await?;
    let id = mcp
        .send_thread_resume_request(ThreadResumeParams {
            thread_id: thread_id.clone(),
            ..Default::default()
        })
        .await?;
    let _: ThreadResumeResponse = mcp.read_response(id).await?;
    let id = mcp
        .send_thread_resume_request(ThreadResumeParams {
            thread_id: thread_id.clone(),
            model_provider: typed_override.then(|| "alternate".to_owned()),
            config: (!typed_override).then(|| {
                std::collections::HashMap::from([("model_provider".into(), json!("alternate"))])
            }),
            ..Default::default()
        })
        .await?;
    let error = mcp
        .read_stream_until_error_message(RequestId::Integer(id))
        .await?;
    assert_eq!(error.error.code, -32600);
    assert!(error.error.message.contains("Close its clients"));
    let id = mcp
        .send_thread_resume_request(ThreadResumeParams {
            thread_id,
            ..Default::default()
        })
        .await?;
    let unchanged: ThreadResumeResponse = mcp.read_response(id).await?;
    assert_eq!(unchanged.model_provider, "mock_provider");
    assert!(
        alternate
            .received_requests()
            .await
            .expect("alternate requests")
            .is_empty()
    );
    Ok(())
}

#[tokio::test]
async fn thread_resume_recovers_after_provider_configuration_is_restored() -> Result<()> {
    let server = create_mock_responses_server_repeating_assistant("Done").await;
    let home = TempDir::new()?;
    mock_responses_config(&server.uri()).write(home.path())?;
    let thread_id = create_saved_gateway_rollout(home.path())?;
    let mut client = TestAppServer::builder()
        .with_codex_home(home.path())
        .build_initialized()
        .await?;
    let params = ThreadResumeParams {
        thread_id,
        ..Default::default()
    };
    let id = client.send_thread_resume_request(params.clone()).await?;
    let error = client
        .read_stream_until_error_message(RequestId::Integer(id))
        .await?;
    assert_eq!(
        error
            .error
            .data
            .as_ref()
            .and_then(|data| data["type"].as_str()),
        Some("modelProviderNotConfigured")
    );

    let config_path = home.path().join("config.toml");
    let config = std::fs::read_to_string(&config_path)?;
    let server_uri = server.uri();
    std::fs::write(
        &config_path,
        format!(
            "{config}\n[model_providers.old_provider]\nname = 'Original provider'\nbase_url = '{server_uri}/v1'\n"
        ),
    )?;
    let id = client
        .send_thread_resume_request(ThreadResumeParams {
            model: Some("gpt-5.2-codex".into()),
            ..params
        })
        .await?;
    let resumed: ThreadResumeResponse = client.read_response(id).await?;
    assert_eq!(resumed.model_provider, "old_provider");
    assert_eq!(resumed.model, "gpt-5.2-codex");
    Ok(())
}
