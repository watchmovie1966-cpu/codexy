//! Unloads old-workspace runtimes while turn admission is paused by the account switch.
//! Resuming a thread builds fresh policy and transport state for the new workspace.

use super::*;

impl ThreadRequestProcessor {
    pub(crate) async fn codexy_release_runtime(
        &self,
        id: &str,
        admission: &crate::turn_admission::TurnAdmission,
    ) -> Result<codex_app_server_protocol::CodexyRuntimeReloadResponse, JSONRPCErrorError> {
        let thread_id =
            ThreadId::from_string(id).map_err(|_| invalid_request("Invalid conversation ID"))?;
        let _pause = admission.pause().await?;
        self.require_idle_for_codexy_switch().await?;
        let removed = self
            .thread_manager
            .remove_thread_for_client(&thread_id)
            .await
            .map_err(|error| core_thread_write_error("provider switch", error))?;
        if let Some(thread) = removed
            && !matches!(
                wait_for_thread_shutdown(&thread).await,
                ThreadShutdownResult::Complete
            )
        {
            return Err(internal_error(
                "The conversation runtime has not stopped; no provider change was committed",
            ));
        }
        self.finalize_thread_teardown(thread_id).await;
        self.outgoing
            .send_server_notification(ServerNotification::ThreadClosed(
                codex_app_server_protocol::ThreadClosedNotification {
                    thread_id: id.to_owned(),
                },
            ))
            .await;
        Ok(codex_app_server_protocol::CodexyRuntimeReloadResponse {
            runtime_reloaded: true,
            credentials_reloaded: false,
            backend_process_id: std::process::id(),
        })
    }

    pub(crate) async fn require_idle_for_codexy_switch(&self) -> Result<(), JSONRPCErrorError> {
        for id in self.thread_manager.list_thread_ids().await {
            if let Ok(thread) = self.thread_manager.get_thread(id).await
                && thread.has_active_turn().await
            {
                return Err(invalid_request(
                    "An answer is still running; wait for it to finish before switching credentials",
                ));
            }
        }
        Ok(())
    }

    pub(crate) async fn unload_for_workspace_switch(&self) -> Result<(), JSONRPCErrorError> {
        let report = self
            .thread_manager
            .shutdown_all_threads_bounded(Duration::from_secs(/*secs*/ 10))
            .await;
        for thread_id in report.completed {
            self.finalize_thread_teardown(thread_id).await;
            self.outgoing
                .send_server_notification(ServerNotification::ThreadClosed(
                    codex_app_server_protocol::ThreadClosedNotification {
                        thread_id: thread_id.to_string(),
                    },
                ))
                .await;
        }
        // A delegated child may have started while its parent was shutting down.
        // Never replace credentials until every runtime has stopped.
        if !report.submit_failed.is_empty()
            || !report.timed_out.is_empty()
            || !self.thread_manager.list_thread_ids().await.is_empty()
        {
            return Err(internal_error(
                "Some threads are still running; retry the workspace switch",
            ));
        }
        Ok(())
    }
}
