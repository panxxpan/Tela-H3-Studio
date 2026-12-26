Option Explicit

Dim fso, sh, root, pyw, serverScript, url
Dim edgeCandidates, edgePath, i, http, online

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

root = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = root
pyw = root & "\runtime\python\pythonw.exe"
serverScript = root & "\app\server.py"
url = "http://127.0.0.1:17960/"

If Not fso.FileExists(pyw) Then
  MsgBox "ImageHub portable Python was not found:" & vbCrLf & pyw, 16, "ImageHub"
  WScript.Quit 1
End If

online = False
On Error Resume Next
Set http = CreateObject("MSXML2.XMLHTTP")
http.Open "GET", url & "api/health", False
http.Send
If Err.Number = 0 Then
  If http.Status = 200 Then online = True
End If
On Error Goto 0

If Not online Then
  sh.Run """" & pyw & """ """ & serverScript & """ --no-browser", 0, False
  WScript.Sleep 1800
End If

edgeCandidates = Array( _
  sh.ExpandEnvironmentStrings("%ProgramFiles(x86)%") & "\Microsoft\Edge\Application\msedge.exe", _
  sh.ExpandEnvironmentStrings("%ProgramFiles%") & "\Microsoft\Edge\Application\msedge.exe", _
  sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Microsoft\Edge\Application\msedge.exe" _
)

edgePath = ""
For i = 0 To UBound(edgeCandidates)
  If fso.FileExists(edgeCandidates(i)) Then
    edgePath = edgeCandidates(i)
    Exit For
  End If
Next

If edgePath <> "" Then
  sh.Run """" & edgePath & """ --app=" & url & " --window-size=1480,980", 1, False
Else
  sh.Run "rundll32 url.dll,FileProtocolHandler " & url, 1, False
End If
