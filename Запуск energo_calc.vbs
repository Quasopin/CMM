' Run energo_calc without any console window, not even a short flash.
' Uses pythonw from .venv or venv next to this file, otherwise pythonw from PATH.
' Startup errors go to %USERPROFILE%\.energo_calc\energo_calc.log
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = "pythonw"
If fso.FileExists(dir & "\venv\Scripts\pythonw.exe") Then pyw = """" & dir & "\venv\Scripts\pythonw.exe"""
If fso.FileExists(dir & "\.venv\Scripts\pythonw.exe") Then pyw = """" & dir & "\.venv\Scripts\pythonw.exe"""
args = ""
For Each a In WScript.Arguments
    args = args & " """ & a & """"
Next
sh.CurrentDirectory = dir
sh.Run pyw & " -m energo_calc.ui.shell" & args, 0, False
