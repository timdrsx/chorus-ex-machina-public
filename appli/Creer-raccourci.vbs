' Chorus ex machina : crée (ou remplace) sur le Bureau les raccourcis « Chorus ex machina » (Lancer.vbs)
' et « Arrêter Chorus ex machina » (Arreter.vbs), qui pointent sur CE dossier appli.
' À relancer si le dossier du projet change de place.
' Ce fichier est en Windows-1252 : Windows Script Host ne lit pas l'UTF-8.
Option Explicit

Dim sh, fso, ici, bureau, wscript_exe, icone
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
ici = fso.GetParentFolderName(WScript.ScriptFullName)
bureau = sh.SpecialFolders("Desktop")
wscript_exe = sh.ExpandEnvironmentStrings("%SystemRoot%") & "\System32\wscript.exe"
icone = ici & "\chorus.ico"
If Not fso.FileExists(icone) Then icone = wscript_exe

Cree bureau & "\Chorus ex machina.lnk", ici & "\Lancer.vbs", "Lance Chorus ex machina (http://127.0.0.1:8642)"
Cree bureau & "\Arrêter Chorus ex machina.lnk", ici & "\Arreter.vbs", "Arrête le serveur de Chorus ex machina"
MsgBox "Raccourcis créés sur le Bureau, vers :" & vbCrLf & ici, vbInformation, "Chorus ex machina"

Sub Cree(chemin, script, description)
    Dim r
    Set r = sh.CreateShortcut(chemin)
    r.TargetPath = wscript_exe
    r.Arguments = Chr(34) & script & Chr(34)
    r.WorkingDirectory = ici
    r.IconLocation = icone & ",0"
    r.Description = description
    r.WindowStyle = 1
    r.Save
End Sub
