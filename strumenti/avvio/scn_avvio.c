/* SCN.exe: l'avvio di SCN per Windows, con l'icona di SCN (un .bat non puo' averla).
   Cerca il programma accanto a se': prima nella cartella "programma" (pacchetto 4.24+), poi nella stessa cartella
   (installazione di prima). Avvia python\pythonw.exe window.py; se manca il Python del pacchetto usa SCN.bat.
   Compilato con: x86_64-w64-mingw32-gcc -Os -s -municode -mwindows scn_avvio.c scn_avvio.res -o SCN.exe */
#include <windows.h>

static int exists(const wchar_t *p) { DWORD a = GetFileAttributesW(p); return a != INVALID_FILE_ATTRIBUTES; }

static void join(wchar_t *out, const wchar_t *a, const wchar_t *b) {
    lstrcpyW(out, a); int n = lstrlenW(out);
    if (n && out[n - 1] != L'\\') lstrcatW(out, L"\\");
    lstrcatW(out, b);
}

static int run_from(const wchar_t *dir) {
    wchar_t py[2048], script[2048], cmd[4200], bat[2048];
    join(py, dir, L"python\\pythonw.exe"); join(script, dir, L"window.py"); join(bat, dir, L"SCN.bat");
    if (exists(py) && exists(script)) {
        STARTUPINFOW si; PROCESS_INFORMATION pi;
        ZeroMemory(&si, sizeof si); si.cb = sizeof si; ZeroMemory(&pi, sizeof pi);
        wsprintfW(cmd, L"\"%s\" \"%s\"", py, script);
        if (CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
            CloseHandle(pi.hThread); CloseHandle(pi.hProcess); return 1;
        }
    }
    if (exists(bat)) {
        if ((INT_PTR)ShellExecuteW(NULL, L"open", bat, NULL, dir, SW_SHOWMINNOACTIVE) > 32) return 1;
    }
    return 0;
}

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, PWSTR args, int show) {
    wchar_t me[2048], dir[2048], prog[2048];
    (void)h; (void)p; (void)args; (void)show;
    DWORD n = GetModuleFileNameW(NULL, me, 2048);
    if (!n || n >= 2048) return 1;
    lstrcpyW(dir, me);
    for (int i = lstrlenW(dir) - 1; i >= 0; i--) if (dir[i] == L'\\') { dir[i] = 0; break; }
    join(prog, dir, L"programma");
    if (run_from(prog) || run_from(dir)) return 0;
    MessageBoxW(NULL,
        L"Non trovo i file di SCN accanto a SCN.exe.\n\n"
        L"Lo zip va estratto TUTTO: tasto destro sullo zip > Estrai tutto, poi apri SCN nella cartella estratta.\n"
        L"Non spostare SCN.exe fuori dalla sua cartella (per averlo sul desktop SCN crea da solo un collegamento).\n\n"
        L"SCN files not found next to SCN.exe. Extract the WHOLE zip (right-click > Extract All) and open SCN from "
        L"the extracted folder.",
        L"SCN", MB_OK | MB_ICONWARNING);
    return 2;
}
