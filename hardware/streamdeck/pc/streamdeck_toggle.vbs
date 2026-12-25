' Schaltet die Stream-Deck-Bridge ein/aus (Toggle)
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
Set procs = wmi.ExecQuery("SELECT * FROM Win32_Process WHERE Name='pythonw.exe' AND CommandLine LIKE '%streamdeck_bridge.py%'")

If procs.Count > 0 Then
    For Each p In procs
        p.Terminate()
    Next
    sh.Popup "Stream Deck AUS", 1, "Stream Deck", 64
Else
    sh.CurrentDirectory = dir
    sh.Run "pythonw """ & dir & "\streamdeck_bridge.py""", 0, False
    sh.Popup "Stream Deck AN", 1, "Stream Deck", 64
End If
