' Chorus ex machina : lance le serveur sans fenêtre et ouvre http://127.0.0.1:8642 dans le navigateur.
' - déjà lancé : ouvre seulement la page ;
' - sinon : démarre serveur.py avec le Python du .venv le plus proche (en remontant depuis ce dossier),
'   sortie et erreurs dans appli\journaux\serveur.log (le lancement précédent dans serveur-precedent.log).
' Arrêter : Arreter.vbs. Option /sans-navigateur : ne pas ouvrir la page (essais).
' Ce fichier est en Windows-1252 : Windows Script Host ne lit pas l'UTF-8.
Option Explicit

Const ADRESSE = "http://127.0.0.1:8642"
Const TITRE = "Chorus ex machina"
Dim sh, fso, ici, py, dossier, journaux, journal, q, commande, navigateur, k, f

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
ici = fso.GetParentFolderName(WScript.ScriptFullName)
q = Chr(34)
navigateur = True
For k = 0 To WScript.Arguments.Count - 1
    If LCase(WScript.Arguments(k)) = "/sans-navigateur" Then navigateur = False
Next

' 1. Déjà lancé, ou en train de démarrer : ouvrir seulement la page
If Repond() Then
    If navigateur Then sh.Run ADRESSE
    WScript.Quit 0
End If
If ServeurVivant() Then
    For k = 1 To 180
        If Repond() Then Exit For
        WScript.Sleep 1000
    Next
    If navigateur Then sh.Run ADRESSE
    WScript.Quit 0
End If

' 2. Python du .venv le plus proche : <racine du dépôt>\.venv (ou au-dessus pour un worktree)
py = ""
dossier = ici
Do While dossier <> ""
    If fso.FileExists(dossier & "\.venv\Scripts\python.exe") Then
        py = dossier & "\.venv\Scripts\python.exe"
        Exit Do
    End If
    dossier = fso.GetParentFolderName(dossier)
Loop
If py = "" Then
    MsgBox "Python introuvable : aucun dossier .venv au-dessus de" & vbCrLf & ici & vbCrLf & vbCrLf & _
           "Créer l'environnement à la racine du projet :" & vbCrLf & _
           "  python -m venv .venv" & vbCrLf & _
           "  .venv\Scripts\python -m pip install -r requirements.txt", vbCritical, TITRE
    WScript.Quit 1
End If

' 3. Journal : on garde le lancement précédent
journaux = ici & "\journaux"
If Not fso.FolderExists(journaux) Then fso.CreateFolder journaux
journal = journaux & "\serveur.log"
If fso.FileExists(journal) Then fso.CopyFile journal, journaux & "\serveur-precedent.log", True
Set f = fso.CreateTextFile(journal, True)
f.WriteLine "=== " & Now & " : lancement par Lancer.vbs avec " & py
f.Close

' 4. Démarrage caché (fenêtre 0) ; -u : le journal se remplit au fil de l'eau
commande = py & q & " -X utf8 -u serveur.py --lanceur"
If Not navigateur Then commande = commande & " --sans-navigateur"
sh.CurrentDirectory = ici
sh.Run "cmd /c " & q & q & commande & " >> " & q & journal & q & " 2>&1" & q, 0, False

' 5. Attendre la réponse ; le serveur ouvre la page lui-même. S'il s'arrête avant, montrer l'erreur.
For k = 1 To 300
    WScript.Sleep 1000
    If Repond() Then WScript.Quit 0
    If k > 5 And Not ServeurVivant() Then
        If MsgBox("Le serveur s'est arrêté au démarrage. Fin du journal :" & vbCrLf & vbCrLf & _
                  FinJournal(journal, 15) & vbCrLf & vbCrLf & "Ouvrir le journal complet ?", _
                  vbCritical + vbYesNo, TITRE) = vbYes Then sh.Run "notepad " & q & journal & q
        WScript.Quit 1
    End If
Next
WScript.Quit 0


Function Repond()
    ' Un serveur Chorus répond-il sur le port 8642 ?
    Dim h
    Repond = False
    On Error Resume Next
    Set h = CreateObject("MSXML2.ServerXMLHTTP.6.0")
    h.setTimeouts 1000, 1000, 3000, 3000
    h.open "GET", ADRESSE & "/api/voix", False
    h.send
    If Err.Number = 0 Then Repond = (h.status = 200)
    Err.Clear
    On Error GoTo 0
End Function

Function ServeurVivant()
    ' Un serveur lancé par ce lanceur tourne-t-il (éventuellement encore en démarrage) ?
    Dim wmi, procs
    Set wmi = GetObject("winmgmts:\\.\root\cimv2")
    Set procs = wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE Name LIKE 'python%' " & _
                              "AND CommandLine LIKE '%serveur.py%--lanceur%'")
    ServeurVivant = (procs.Count > 0)
End Function

Function FinJournal(chemin, n)
    ' n dernières lignes du journal
    Dim t, lignes, i, debut
    FinJournal = ""
    On Error Resume Next
    Dim s
    Set s = CreateObject("ADODB.Stream")  ' le journal est en UTF-8 (python -X utf8)
    s.Type = 2
    s.Charset = "utf-8"
    s.Open
    s.LoadFromFile chemin
    t = s.ReadText
    s.Close
    On Error GoTo 0
    lignes = Split(Replace(t, vbCrLf, vbLf), vbLf)
    debut = UBound(lignes) - n
    If debut < 0 Then debut = 0
    For i = debut To UBound(lignes)
        FinJournal = FinJournal & lignes(i) & vbCrLf
    Next
End Function
