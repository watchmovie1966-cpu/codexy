/* Process lifetime wrapper. Closing it or its parent closes the entire job. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

static wchar_t *quote_argument(const wchar_t *argument) {
    wchar_t *quoted = calloc(wcslen(argument) * 2 + 3, sizeof(wchar_t));
    if (!quoted) return NULL;
    wchar_t *output = quoted;
    *output++ = L'"';
    size_t backslashes = 0;
    for (const wchar_t *cursor = argument; *cursor; ++cursor) {
        if (*cursor == L'\\') { ++backslashes; continue; }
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

static HANDLE parent_process(void) {
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) return NULL;
    PROCESSENTRY32W entry = {0};
    entry.dwSize = sizeof(entry);
    HANDLE parent = NULL;
    if (Process32FirstW(snapshot, &entry)) {
        do {
            if (entry.th32ProcessID == GetCurrentProcessId()) {
                parent = OpenProcess(SYNCHRONIZE, FALSE, entry.th32ParentProcessID);
                break;
            }
        } while (Process32NextW(snapshot, &entry));
    }
    CloseHandle(snapshot);
    return parent;
}

static BOOL WINAPI console_control(DWORD event) {
    return event == CTRL_C_EVENT || event == CTRL_BREAK_EVENT;
}

int wmain(int argc, wchar_t **argv) {
    if (argc < 2) return 1;
    wchar_t **quoted = calloc((size_t)argc, sizeof(*quoted));
    if (!quoted) return 1;
    size_t length = 1;
    for (int i = 1; i < argc; ++i) {
        quoted[i] = quote_argument(argv[i]);
        if (!quoted[i]) return 1;
        length += wcslen(quoted[i]) + 1;
    }
    wchar_t *command = calloc(length, sizeof(wchar_t));
    if (!command) return 1;
    wchar_t *cursor = command;
    for (int i = 1; i < argc; ++i) {
        if (i > 1) *cursor++ = L' ';
        size_t count = wcslen(quoted[i]);
        wmemcpy(cursor, quoted[i], count);
        cursor += count;
        free(quoted[i]);
    }
    free(quoted);
    HANDLE parent = parent_process();
    HANDLE job = CreateJobObjectW(NULL, NULL);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!parent || !job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) {
        fwprintf(stderr, L"Codexy could not initialize process lifetime tracking.\n");
        return 1;
    }
    SetConsoleCtrlHandler(console_control, TRUE);
    STARTUPINFOW startup = {0};
    startup.cb = sizeof(startup);
    startup.dwFlags = STARTF_USESTDHANDLES;
    startup.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    startup.hStdOutput = GetStdHandle(STD_OUTPUT_HANDLE);
    startup.hStdError = GetStdHandle(STD_ERROR_HANDLE);
    PROCESS_INFORMATION child = {0};
    if (!CreateProcessW(argv[1], command, NULL, NULL, TRUE, CREATE_SUSPENDED, NULL, NULL, &startup, &child)) {
        fwprintf(stderr, L"Codexy could not start Node.js (Windows error %lu).\n", GetLastError());
        return 1;
    }
    free(command);
    if (!AssignProcessToJobObject(job, child.hProcess)) {
        TerminateProcess(child.hProcess, 1);
        return 1;
    }
    ResumeThread(child.hThread);
    CloseHandle(child.hThread);
    HANDLE handles[] = {child.hProcess, parent};
    DWORD winner = WaitForMultipleObjects(2, handles, FALSE, INFINITE);
    DWORD status = 1;
    if (winner == WAIT_OBJECT_0) GetExitCodeProcess(child.hProcess, &status);
    CloseHandle(job);
    CloseHandle(parent);
    CloseHandle(child.hProcess);
    return (int)status;
}
