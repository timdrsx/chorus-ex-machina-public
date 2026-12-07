' Chorus ex machina : arrête le serveur lancé par Lancer.vbs (celui qui tourne sans fenêtre).
' Une lecture ou un rendu en cours est interrompu ; l'appli le signale à la relance.
' Option /silencieux : pas de message (essais).
' Ce fichier est en Windows-1252 : Windows Script Host ne lit pas l'UTF-8.
Option Explicit

Const ADRESSE = "http://127.0.0.1:8642"
Const TITRE = "Chorus ex machina"
Dim wmi, procs, p, n, k, silencieux, message

silencieux = False
For k = 0 To WScript.Arguments.Count - 1
    If LCase(WScript.Arguments(k)) = "/silencieux" Then silencieux = True
Next

Set wmi = GetObject("winmgmts:\\.\root\cimv2")
' Le python.exe du .venv relance le Python de base avec la même ligne de commande : on arrête les deux.
Set procs = wmi.ExecQuery("SELECT * FROM Win32_Process WHERE Name LIKE 'python%' " & _
                          "AND CommandLine LIKE '%serveur.py%--lanceur%'")
n = 0
For Each p In procs
    On Error Resume Next
    p.Terminate
    On Error GoTo 0
    n = n + 1
Next

For k = 1 To 10
    If Not Repond() Then Exit For
    WScript.Sleep 500
Next

If n > 0 And Not Repond() Then
    message = "Chorus ex machina est arrêté."
ElseIf Repond() Then
    message = "Un serveur répond encore sur " & ADRESSE & " mais il n'a pas été lancé par Lancer.vbs." & _
              vbCrLf & "Fermer sa fenêtre (Lancer.bat) ou appuyer sur Ctrl+C dedans."
Else
    message = "Chorus ex machina n'était pas lancé."
End If
If Not silencieux Then MsgBox message, vbInformation, TITRE
If InStr(LCase(WScript.FullName), "cscript") > 0 Then WScript.Echo message


Function Repond()
    Dim h
    Repond = False
    On Error Resume Next
    Set h = CreateObject("MSXML2.ServerXMLHTTP.6.0")
    h.setTimeouts 1000, 1000, 2000, 2000
    h.open "GET", ADRESSE & "/api/voix", False
    h.send
    If Err.Number = 0 Then Repond = (h.status = 200)
    Err.Clear
    On Error GoTo 0
End Function
