//! Explicit local channel/account commands for the independent Codexy launcher.

use crate::app_event::AppEvent;
use crate::bottom_pane::SelectionItem;
use crate::bottom_pane::SelectionViewParams;
use crate::chatwidget::ChatWidget;
use crate::slash_command::SlashCommand;
use serde::Serialize;
use std::path::PathBuf;
use tokio::io::AsyncReadExt;
use tokio::io::AsyncWriteExt;

#[derive(Clone, Debug, Serialize)]
#[serde(tag = "kind", content = "value", rename_all = "lowercase")]
pub(crate) enum Switch {
    Provider(String),
    Account(String),
    Reload,
    Vscode,
}

pub(crate) fn available() -> bool {
    std::env::var_os("CODEXY_CONTROL_ADDR").is_some()
        && std::env::var_os("CODEXY_CONTROL_TOKEN").is_some()
}

impl ChatWidget {
    pub(super) fn codexy_allows_command(&mut self, command: SlashCommand) -> bool {
        let allowed = !self.codexy_switch_pending()
            || matches!(
                command,
                SlashCommand::Provider
                    | SlashCommand::Account
                    | SlashCommand::Status
                    | SlashCommand::Warnings
                    | SlashCommand::Pwd
                    | SlashCommand::Copy
                    | SlashCommand::Stop
                    | SlashCommand::Quit
                    | SlashCommand::Exit
            );
        if !allowed {
            self.add_info_message(
                "Wait for the queued channel/account switch to finish before running this command."
                    .into(),
                None,
            );
        }
        allowed
    }

    pub(crate) fn codexy_command(&mut self, command: SlashCommand, args: &str) {
        if !available() {
            self.add_error_message("Use the codexy launcher for channel/account switching.".into());
            return;
        }
        let args = args.trim();
        if command == SlashCommand::Vscode {
            self.queue_codexy_switch(Switch::Vscode);
            return;
        }
        if command == SlashCommand::Account && args == "reload" {
            self.queue_codexy_switch(Switch::Reload);
            return;
        }
        let choices: Vec<(String, String)> = if command == SlashCommand::Provider {
            let mut providers: Vec<_> = self
                .config
                .model_providers
                .iter()
                .map(|(id, provider)| {
                    let official = id == "openai" || provider.requires_openai_auth;
                    let rank = if id == "openai" {
                        0
                    } else if official {
                        1
                    } else {
                        2
                    };
                    let label = if official {
                        format!("{id} — {} (official account)", provider.name)
                    } else {
                        format!("{id} — {}", provider.name)
                    };
                    (rank, id.clone(), label)
                })
                .collect();
            providers.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
            providers
                .into_iter()
                .map(|(_, id, label)| (id, label))
                .collect()
        } else {
            shared_accounts()
        };
        if !args.is_empty() {
            let matches: Vec<_> = choices
                .iter()
                .filter(|(id, label)| {
                    id == args
                        || label.eq_ignore_ascii_case(args)
                        || (command == SlashCommand::Account
                            && label
                                .split(" — ")
                                .next()
                                .is_some_and(|email| email.eq_ignore_ascii_case(args)))
                })
                .collect();
            if matches.len() != 1 {
                self.add_error_message(format!(
                    "Unknown or ambiguous selection. Use /{} to choose from the list.",
                    command.command()
                ));
                return;
            }
            let id = matches[0].0.clone();
            self.queue_codexy_switch(if command == SlashCommand::Provider {
                Switch::Provider(id)
            } else {
                Switch::Account(id)
            });
            return;
        }
        let mut items: Vec<SelectionItem> = choices
            .into_iter()
            .map(|(id, label)| {
                let switch = if command == SlashCommand::Provider {
                    Switch::Provider(id)
                } else {
                    Switch::Account(id)
                };
                SelectionItem {
                    name: label,
                    dismiss_on_select: true,
                    actions: vec![Box::new(move |tx| {
                        tx.send(AppEvent::CodexySwitch(switch.clone()));
                    })],
                    ..Default::default()
                }
            })
            .collect();
        if command == SlashCommand::Account {
            items.push(SelectionItem {
                name: "Reload current credentials (/account reload)".into(),
                description: Some(
                    "Apply auth.json after selecting an account in Codex Accounts Manager".into(),
                ),
                dismiss_on_select: true,
                actions: vec![Box::new(|tx| {
                    tx.send(AppEvent::CodexySwitch(Switch::Reload));
                })],
                ..Default::default()
            });
        }
        self.bottom_pane.show_selection_view(SelectionViewParams {
            title: Some(
                if command == SlashCommand::Provider {
                    "Switch this conversation's provider"
                } else {
                    "Switch official account"
                }
                .into(),
            ),
            subtitle: Some(if command == SlashCommand::Provider {
                format!("Current provider: {}. Changes wait for the current answer to finish.", self.config.model_provider_id)
            } else {
                "Apply the official account to this conversation; relay channels switch to openai after the current answer finishes.".into()
            }),
            items,
            ..Default::default()
        });
    }

    pub(crate) fn queue_codexy_switch(&mut self, switch: Switch) {
        if self.codexy_switch_in_progress || self.pending_codexy_switch.is_some() {
            self.add_info_message("A channel/account switch is already queued.".into(), None);
        } else if self.is_user_turn_pending_or_running() || self.bottom_pane.is_task_running() {
            self.pending_codexy_switch = Some(switch);
            self.add_info_message(
                if matches!(self.pending_codexy_switch, Some(Switch::Vscode)) {
                    "VS Code handoff queued. It will run after the current answer finishes."
                } else {
                    "Switch queued. It will run after the current answer finishes."
                }
                .into(),
                None,
            );
        } else {
            self.codexy_switch_in_progress = true;
            self.app_event_tx.send(AppEvent::CodexyApplySwitch(switch));
        }
    }

    pub(crate) fn codexy_switch_pending(&self) -> bool {
        self.pending_codexy_switch.is_some() || self.codexy_switch_in_progress
    }

    pub(crate) fn finish_codexy_queue(&mut self) {
        if let Some(switch) = self.pending_codexy_switch.take() {
            self.codexy_switch_in_progress = true;
            self.app_event_tx.send(AppEvent::CodexyApplySwitch(switch));
        }
    }
}

fn shared_accounts() -> Vec<(String, String)> {
    let Some(directory) = std::env::var_os("CODEXY_ACCOUNTS_DIR").map(PathBuf::from) else {
        return Vec::new();
    };
    let mut accounts = Vec::new();
    for entry in std::fs::read_dir(directory).into_iter().flatten().flatten() {
        if entry.path().extension().is_none_or(|ext| ext != "json") {
            continue;
        }
        let Ok(raw) = std::fs::read(entry.path()) else {
            continue;
        };
        let Ok(value) = serde_json::from_slice::<serde_json::Value>(&raw) else {
            continue;
        };
        let (Some(id), Some(email)) = (value["id"].as_str(), value["email"].as_str()) else {
            continue;
        };
        accounts.push((
            id.to_owned(),
            format!(
                "{email} — {} ({id})",
                value["account_name"]
                    .as_str()
                    .filter(|s| !s.is_empty())
                    .unwrap_or("ChatGPT")
            ),
        ));
    }
    accounts.sort();
    accounts.dedup_by(|a, b| a.0 == b.0);
    accounts
}

/// The launcher owns this loopback endpoint. Neither credentials nor provider keys travel here.
async fn control_request(
    switch: &Switch,
    thread_id: codex_protocol::ThreadId,
) -> Result<serde_json::Value, String> {
    let address =
        std::env::var("CODEXY_CONTROL_ADDR").map_err(|_| "Codexy control endpoint is missing.")?;
    let port = address
        .strip_prefix("127.0.0.1:")
        .and_then(|p| p.parse::<u16>().ok())
        .filter(|p| *p != 0)
        .ok_or("Invalid Codexy control endpoint.")?;
    let token =
        std::env::var("CODEXY_CONTROL_TOKEN").map_err(|_| "Codexy control token is missing.")?;
    if !token
        .bytes()
        .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
    {
        return Err("Invalid Codexy control token.".into());
    }
    let mut command = serde_json::to_value(switch).map_err(|_| "Invalid switch command.")?;
    command["threadId"] = serde_json::Value::String(thread_id.to_string());
    let body = serde_json::to_string(&command).map_err(|_| "Invalid switch command.")?;
    let operation = async {
        let mut socket = tokio::net::TcpStream::connect((std::net::Ipv4Addr::LOCALHOST, port))
            .await
            .map_err(|_| "Cannot connect to the Codexy launcher.")?;
        let request = format!(
            "POST /switch HTTP/1.1\r\nHost: {address}\r\nAuthorization: Bearer {token}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            body.len()
        );
        socket
            .write_all(request.as_bytes())
            .await
            .map_err(|_| "Cannot send the switch command.")?;
        let mut raw = Vec::new();
        socket
            .take(64 * 1024)
            .read_to_end(&mut raw)
            .await
            .map_err(|_| "Cannot read the switch result.")?;
        let raw = String::from_utf8(raw).map_err(|_| "Invalid switch result.")?;
        let (header, body) = raw
            .split_once("\r\n\r\n")
            .ok_or("Invalid switch response.")?;
        let result: serde_json::Value =
            serde_json::from_str(body).map_err(|_| "Invalid switch response.")?;
        if !header.starts_with("HTTP/1.1 200 ") {
            return Err(result["error"]
                .as_str()
                .unwrap_or("Switch failed.")
                .to_owned());
        }
        Ok(result)
    };
    tokio::time::timeout(std::time::Duration::from_secs(170), operation)
        .await
        .map_err(|_| "Codexy control request timed out.".to_owned())?
}

pub(crate) async fn prepare_vscode(thread_id: codex_protocol::ThreadId) -> Result<(), String> {
    let result = control_request(&Switch::Vscode, thread_id).await?;
    if result["prepared"].as_bool() != Some(true) {
        return Err("VS Code could not prepare this conversation.".into());
    }
    Ok(())
}

pub(crate) async fn apply(
    switch: &Switch,
    thread_id: codex_protocol::ThreadId,
) -> Result<String, String> {
    let result = control_request(switch, thread_id).await?;
    let endpoint = result["endpoint"]
        .as_str()
        .ok_or("Missing replacement endpoint.")?;
    let valid = endpoint
        .strip_prefix("ws://127.0.0.1:")
        .and_then(|p| p.parse::<u16>().ok())
        .is_some_and(|p| p != 0);
    if !valid {
        return Err("Invalid replacement endpoint.".into());
    }
    Ok(endpoint.to_owned())
}
