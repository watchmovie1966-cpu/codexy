//! Reconnect the existing terminal view after an explicitly requested local backend switch.
use super::*;
use crate::RemoteAppServerEndpoint;
use crate::chatwidget::codexy_control::Switch;

impl App {
    pub(super) async fn apply_codexy_switch(&mut self, switch: Switch) {
        let private_backend = matches!(&self.app_server_target,
            AppServerTarget::Remote { endpoint: RemoteAppServerEndpoint::WebSocket { websocket_url, auth_token } }
            if websocket_url.starts_with("ws://127.0.0.1:") && auth_token.is_some());
        if !crate::chatwidget::codexy_control::available()
            || !private_backend
            || self.primary_thread_id != self.chat_widget.thread_id()
            || self.chat_widget.is_read_only_view()
        {
            self.chat_widget.codexy_switch_in_progress = false;
            self.chat_widget.add_error_message(
                "Return to the main Codexy conversation before switching channels/accounts.".into(),
            );
            return;
        }
        // Wait for every answer owned by this private server before releasing a runtime.
        for channel in self.threads.thread_event_channels.values() {
            if channel.backend_id != self.app_server_backend_id {
                continue;
            }
            if channel.store.lock().await.active_turn_id().is_some() {
                let tx = self.app_event_tx.clone();
                tokio::spawn(async move {
                    tokio::time::sleep(Duration::from_millis(200)).await;
                    tx.send(AppEvent::CodexyApplySwitch(switch));
                });
                return;
            }
        }
        if matches!(switch, Switch::Vscode) {
            let Some(id) = self.chat_widget.thread_id() else {
                self.chat_widget.codexy_switch_in_progress = false;
                return;
            };
            self.chat_widget.add_info_message(
                "Preparing VS Code. This terminal will close after Codexy is ready to continue the same conversation.".into(),
                None,
            );
            let tx = self.app_event_tx.clone();
            tokio::spawn(async move {
                let result = crate::chatwidget::codexy_control::prepare_vscode(id).await;
                tx.send(AppEvent::CodexyVscodePrepared(result));
            });
            return;
        }
        let provider = match &switch {
            Switch::Provider(provider) => provider.clone(),
            Switch::Account(_) | Switch::Reload => {
                let config = self.chat_widget.config_ref();
                if config.model_provider.requires_openai_auth {
                    config.model_provider_id.clone()
                } else {
                    "openai".to_owned()
                }
            }
            Switch::Vscode => return,
        };
        let Some(_) = self
            .chat_widget
            .config_ref()
            .model_providers
            .get(&provider)
            .cloned()
        else {
            self.chat_widget.codexy_switch_in_progress = false;
            self.chat_widget
                .add_error_message("The selected provider is no longer configured.".into());
            return;
        };
        if self
            .config
            .config_layer_stack
            .required_model_provider()
            .is_some_and(|required| required != provider)
        {
            self.chat_widget.codexy_switch_in_progress = false;
            self.chat_widget.add_error_message(
                "The selected provider is blocked by managed configuration.".into(),
            );
            return;
        }
        self.chat_widget.add_info_message(
            format!(
                "Hot-switching channel/account in the running server. Destination: {provider}…"
            ),
            None,
        );
        let Some(id) = self.chat_widget.thread_id() else {
            self.chat_widget.codexy_switch_in_progress = false;
            return;
        };
        let tx = self.app_event_tx.clone();
        // Pause event replay while the old runtime closes. The server and terminal
        // remain alive; the existing draft is retained by the normal reconnect path.
        self.begin_reconnect();
        tokio::spawn(async move {
            let result = crate::chatwidget::codexy_control::apply(&switch, id).await;
            tx.send(AppEvent::CodexySwitched { provider, result });
        });
    }

    pub(super) fn finish_codexy_switch(
        &mut self,
        provider: String,
        result: Result<String, String>,
    ) {
        let endpoint = match result {
            Ok(endpoint) => endpoint,
            Err(error) => {
                self.chat_widget.codexy_switch_in_progress = false;
                self.chat_widget.add_error_message(error);
                self.chat_widget.maybe_send_next_queued_input();
                return;
            }
        };
        let Some(info) = self.config.model_providers.get(&provider).cloned() else {
            self.chat_widget.codexy_switch_in_progress = false;
            self.chat_widget.add_error_message(
                "The provider configuration is unavailable after reconnecting.".into(),
            );
            return;
        };
        // Reattach to the same server and capability, loading only a new thread runtime.
        let auth_token = match &self.app_server_target {
            AppServerTarget::Remote {
                endpoint: RemoteAppServerEndpoint::WebSocket { auth_token, .. },
            } => auth_token.clone(),
            _ => None,
        };
        self.app_server_target = AppServerTarget::Remote {
            endpoint: RemoteAppServerEndpoint::WebSocket {
                websocket_url: endpoint,
                auth_token,
            },
        };
        self.config.model_provider_id.clone_from(&provider);
        self.config.model_provider = info;
        self.harness_overrides.model_provider = Some(provider.clone());
        self.reconnect.codexy_provider = Some(provider);
        self.begin_reconnect();
    }
}
