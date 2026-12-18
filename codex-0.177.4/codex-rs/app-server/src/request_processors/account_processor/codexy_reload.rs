//! Explicit credential reload at an idle boundary. The server and its clients stay alive.
use super::*;
use codex_app_server_protocol::CodexyRuntimeReloadResponse;
use codex_login::AuthCredentialsStoreMode;

impl AccountRequestProcessor {
    pub(crate) async fn codexy_reload_credentials(
        &self,
        threads: &crate::request_processors::ThreadRequestProcessor,
        admission: &crate::turn_admission::TurnAdmission,
    ) -> Result<CodexyRuntimeReloadResponse, JSONRPCErrorError> {
        if self.auth_manager.has_external_auth()
            || self.auth_manager.is_workload_identity_selected()
        {
            return Err(invalid_request(
                "Host-owned credentials cannot be replaced with file credentials",
            ));
        }
        if self.active_login.lock().await.is_some() {
            return Err(invalid_request(
                "Finish or cancel the current login before reloading credentials",
            ));
        }
        if !matches!(
            self.config.cli_auth_credentials_store_mode,
            AuthCredentialsStoreMode::File | AuthCredentialsStoreMode::Auto
        ) {
            return Err(invalid_request(
                "Configure file or auto credential storage before applying auth.json",
            ));
        }
        // Reject missing/malformed files before unloading anything. Never include file
        // contents or parser diagnostics in an error sent to a client.
        let raw = tokio::fs::read(self.config.codex_home.join("auth.json"))
            .await
            .map_err(|_| invalid_request("The current auth.json cannot be read"))?;
        let auth: serde_json::Value = serde_json::from_slice(&raw)
            .map_err(|_| invalid_request("The current auth.json is invalid"))?;
        let valid = auth["OPENAI_API_KEY"]
            .as_str()
            .is_some_and(|s| !s.is_empty())
            || (auth["tokens"]["access_token"]
                .as_str()
                .is_some_and(|s| !s.is_empty())
                && auth["tokens"]["id_token"]
                    .as_str()
                    .is_some_and(|s| !s.is_empty()));
        if !valid {
            return Err(invalid_request(
                "The current auth.json has no usable credentials",
            ));
        }
        let _pause = admission.pause().await?;
        threads.require_idle_for_codexy_switch().await?;
        threads.unload_for_workspace_switch().await?;
        self.auth_manager.reload_with_cached_auth().await
            .map_err(|_| invalid_request("The selected credentials could not be loaded; the previous identity was retained"))?;
        let auth_changes = self.auth_manager.auth_change_state_receiver();
        let owner_generation = auth_changes.borrow().owner_generation;
        self.thread_manager
            .invalidate_mcp_runtimes_for(McpRefreshReason::AccountAuthReloaded)
            .await;
        self.config_manager
            .update_managed_config_loader(self.auth_manager.clone(), &self.config)
            .await;
        self.config_manager
            .sync_default_client_residency_requirement()
            .await;
        self.model_catalog.invalidate().await;
        Self::maybe_refresh_plugin_caches_for_current_config(
            &self.config_manager,
            &self.thread_manager,
            self.auth_manager.auth_cached(),
        )
        .await;
        self.outgoing
            .send_account_notification(
                None,
                &auth_changes,
                owner_generation,
                AccountNotification::Updated(self.current_account_updated_notification()),
            )
            .await;
        Ok(CodexyRuntimeReloadResponse {
            runtime_reloaded: true,
            credentials_reloaded: true,
            backend_process_id: std::process::id(),
        })
    }
}
