Option Explicit
Dim shell, fs, raiz, app, devApp, url, http, pronta, tentativa
Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
raiz = fs.GetParentFolderName(WScript.ScriptFullName)
app = raiz & "\ollie-master-next\src-tauri\target\release\ollie-master-next.exe"
devApp = raiz & "\ollie-master-next\src-tauri\target\debug\ollie-master-next.exe"
If fs.FileExists(devApp) Then
  If Not fs.FileExists(app) Then
    app = devApp
  ElseIf fs.GetFile(devApp).DateLastModified > fs.GetFile(app).DateLastModified Then
    app = devApp
  End If
End If
url = "http://127.0.0.1:1420/"
If Not fs.FileExists(app) Then
  MsgBox "O executável da Ollie não foi encontrado: " & app, vbExclamation, "Ollie"
  WScript.Quit 1
End If
Set http = CreateObject("WinHttp.WinHttpRequest.5.1")
pronta = False
On Error Resume Next
http.Open "GET", url, False
http.Send
pronta = (Err.Number = 0 And http.Status = 200)
Err.Clear
On Error GoTo 0
If Not pronta Then
  shell.Run "cmd.exe /d /c cd /d " & Chr(34) & raiz & "\ollie-master-next" & Chr(34) & " && npm run dev -- --host 127.0.0.1", 0, False
  For tentativa = 1 To 60
    WScript.Sleep 500
    On Error Resume Next
    http.Open "GET", url, False
    http.Send
    pronta = (Err.Number = 0 And http.Status = 200)
    Err.Clear
    On Error GoTo 0
    If pronta Then Exit For
  Next
End If
If Not pronta Then
  MsgBox "A interface da Ollie não iniciou na porta 1420.", vbExclamation, "Ollie"
  WScript.Quit 1
End If
shell.Run Chr(34) & app & Chr(34), 1, False
