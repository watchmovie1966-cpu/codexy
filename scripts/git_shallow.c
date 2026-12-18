/* Build-local Git adapter: Cargo pins exact revisions, so fetch only their shallow history. */
#include <errno.h>
#include <process.h>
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

int wmain(int argc, wchar_t **argv) {
    const wchar_t *git = _wgetenv(L"CODEX_BUILD_REAL_GIT");
    if (!git || !*git) {
        fputws(L"CODEX_BUILD_REAL_GIT is required.\n", stderr);
        return 127;
    }
    int fetch_index = -1;
    for (int i = 1; i < argc; ++i) {
        if (wcscmp(argv[i], L"fetch") == 0) {
            fetch_index = i;
            break;
        }
    }
    const wchar_t **forward = calloc((size_t)argc + 2, sizeof(*forward));
    if (!forward) return 127;
    forward[0] = L"git";
    int next = 1;
    for (int i = 1; i < argc; ++i) {
        forward[next++] = quote_argument(argv[i]);
        if (!forward[next - 1]) return 127;
        if (i == fetch_index) forward[next++] = L"--depth=1";
    }
    intptr_t result = _wspawnv(_P_WAIT, git, forward);
    if (result == -1) {
        fprintf(stderr, "Could not run the build-local Git adapter: errno %d\n", errno);
        return 127;
    }
    return (int)result;
}
