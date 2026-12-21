' Silent single-launcher for Toothless (no extra black CMD windows!)
Option Explicit
Dim shell, fso, baseDir, backendRunning, http
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)

' Check if backend is already running on 127.0.0.1:8765
backendRunning = False
On Error Resume Next
Set http = CreateObject("MSXML2.XMLHTTP")
http.Open "GET", "http://127.0.0.1:8765/health", False
http.Send
If Err.Number = 0 And http.Status = 200 Then
    backendRunning = True
End If
On Error GoTo 0

If Not backendRunning Then
    shell.CurrentDirectory = baseDir & "\backend"
    ' Use python (not pythonw) with window style 0 (hidden) so uvicorn has valid stdout/stderr
    shell.Run "cmd /c python -m uvicorn main:app --host 127.0.0.1 --port 8765 > toothless.log 2>&1", 0, False
    WScript.Sleep 2000
End If

' Launch floating Toothless desktop pet with no console window
shell.CurrentDirectory = baseDir
shell.Run "pythonw """ & baseDir & "\avatar\toothless_app.py""", 0, False
