' Inkfont - windowless desktop launcher (ASCII-safe VBScript).
Option Explicit
Dim sh, fso, here, ws, candidates, i, py, winStyle, cmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
ws = fso.GetParentFolderName(here)
sh.CurrentDirectory = here

candidates = Array( _
    here & "\.venv\Scripts\pythonw.exe", _
    ws & "\.venv\Scripts\pythonw.exe", _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python312\pythonw.exe", _
    sh.ExpandEnvironmentStrings("%ProgramFiles%") & "\Python312\pythonw.exe", _
    sh.ExpandEnvironmentStrings("%USERPROFILE%") & "\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe", _
    here & "\build\runtime\pythonw.exe", _
    here & "\dist\Inkfont\runtime\pythonw.exe", _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python311\pythonw.exe", _
    sh.ExpandEnvironmentStrings("%ProgramFiles%") & "\Python311\pythonw.exe" _
)

py = ""
winStyle = 1
For i = 0 To UBound(candidates)
    On Error Resume Next
    If fso.FileExists(candidates(i)) Then
        If Err.Number = 0 Then
            py = candidates(i)
            Exit For
        End If
    End If
    Err.Clear
    On Error GoTo 0
Next

If py = "" Then
    cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & here & "\run.ps1"""
    sh.Run cmd, 0, False
Else
    cmd = """" & py & """ """ & here & "\app.py"""
    sh.Run cmd, winStyle, False
End If
