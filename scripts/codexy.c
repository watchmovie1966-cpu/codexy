/* Native console entrypoint for the local provider-resume build. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
#include "codexy_config.h"

static wchar_t *quote_argument(const wchar_t *argument) {
    wchar_t *quoted = calloc(wcslen(argument) * 2 + 3, sizeof(wchar_t));
    if (!quoted) return NULL;
    wchar_t *output = quoted;
    *output++ = L'"';
    size_t backslashes = 0;
    for (const wchar_t *cursor = argument; *cursor; ++cursor) {
        if (*cursor == L'\\') {
            ++backslashes;
            continue;
        }
        size_t count = *cursor == L'"' ? backslashes * 2 + 1 : backslashes;
        while (count--) *output++ = L'\\';
        *output++ = *cursor;
        backslashes = 0;
    }
    for (size_t i = 0; i < backslashes * 2; ++i) *output++ = L'\\';
    *output++ = L'"';
    *output = 0;
    return quoted;
}

static BOOL WINAPI handle_console_control(DWORD event) {
    /* The Python launcher and terminal own Ctrl+C and private-backend cleanup. */
    return event == CTRL_C_EVENT || event == CTRL_BREAK_EVENT;
}

int wmain(int argc, wchar_t **argv) {
    const wchar_t **arguments = calloc((size_t)argc + 2, sizeof(*arguments));
    if (!arguments) return 1;
    arguments[0] = CODEXY_PYTHON_PATH;
    arguments[1] = CODEXY_LAUNCH_PATH;
    for (int i = 1; i < argc; ++i) arguments[i + 1] = argv[i];
    wchar_t **quoted = calloc((size_t)argc + 1, sizeof(*quoted));
    if (!quoted) return 1;
    size_t length = 1;
    for (int i = 0; i < argc + 1; ++i) {
        quoted[i] = quote_argument(arguments[i]);
        if (!quoted[i]) return 1;
        length += wcslen(quoted[i]) + 1;
    }
    wchar_t *command = calloc(length, sizeof(wchar_t));
    if (!command) return 1;
    wchar_t *cursor = command;
    for (int i = 0; i < argc + 1; ++i) {
        if (i) *cursor++ = L' ';
        size_t count = wcslen(quoted[i]);
        wmemcpy(cursor, quoted[i], count);
        cursor += count;
        free(quoted[i]);
    }
    free(quoted);
    free(arguments);
    SetConsoleCtrlHandler(handle_console_control, TRUE);
    STARTUPINFOW startup = {0};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process = {0};
    if (!CreateProcessW(CODEXY_PYTHON_PATH, command, NULL, NULL, TRUE, 0,
                        NULL, NULL, &startup, &process)) {
        fwprintf(stderr, L"codexy: could not start the custom launcher (Windows error %lu).\n", GetLastError());
        free(command);
        return 1;
    }
    free(command);
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD status = 1;
    GetExitCodeProcess(process.hProcess, &status);
    CloseHandle(process.hProcess);
    return (int)status;
}
