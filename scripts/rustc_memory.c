/* Version-pinned build scheduling for the largest workspace crates. */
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
    if (argc < 2) return 127;
    const wchar_t *compiler = argv[1];
    const wchar_t *crate = NULL;
    for (int i = 2; i + 1 < argc; ++i) {
        if (wcscmp(argv[i], L"--crate-name") == 0) {
            crate = argv[i + 1];
            break;
        }
    }
    int limited = crate && (
        wcscmp(crate, L"codex") == 0 ||
        wcscmp(crate, L"codex_cli") == 0 ||
        wcscmp(crate, L"codex_tui") == 0 ||
        wcscmp(crate, L"codex_core") == 0 ||
        wcscmp(crate, L"codex_app_server") == 0 ||
        wcscmp(crate, L"provider_resume") == 0 ||
        wcscmp(crate, L"all") == 0);
    const wchar_t **forward = calloc((size_t)argc + 8, sizeof(*forward));
    if (!forward) return 127;
    forward[0] = L"rustc";
    int next = 1;
    for (int i = 2; i < argc; ++i) {
        forward[next++] = quote_argument(argv[i]);
        if (!forward[next - 1]) return 127;
    }
    if (limited) {
        /* Only these crates may use the pinned compiler's scheduling options. */
        if (_wputenv_s(L"RUSTC_BOOTSTRAP", crate) != 0) return 127;
        forward[next++] = L"-Zunstable-options";
        forward[next++] = L"--jobs-frontend=1";
        forward[next++] = L"--jobs-backend=1";
        forward[next++] = crate && wcscmp(crate, L"codex") == 0
            ? L"-Ccodegen-units=1024" : L"-Ccodegen-units=256";
        if (wcscmp(crate, L"codex") == 0 || wcscmp(crate, L"codex_tui") == 0) {
            forward[next++] = L"-Zfewer-names=yes";
            forward[next++] = L"-Zmir-opt-level=0";
        }
        if (wcscmp(crate, L"codex_tui") == 0) {
            forward[next++] = L"--cap-lints=allow";
        }
    }
    intptr_t result = _wspawnv(_P_WAIT, compiler, forward);
    if (result == -1) {
        fprintf(stderr, "Could not start the pinned Rust compiler: errno %d\n", errno);
        return 127;
    }
    return (int)result;
}
