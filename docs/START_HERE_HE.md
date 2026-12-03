<div dir="rtl">

# מתחילים כאן

## 1. מיקום Repository

```text
<PROJECT_ROOT>
```

זהו ה-Source of Truth היחיד. אין ליצור או להשתמש בעותק נוסף של הפלטפורמה, ואין להעביר אותה אל `%USERPROFILE%\.shabi\platform`.

## 2. התקנת ה-CLI

```powershell
cd "<PROJECT_ROOT>"
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## 3. בדיקת סביבת העבודה

```powershell
shabi doctor
```

## 4. חיבור פרויקט ראשון

```powershell
.\scripts\new-project-adapter.ps1 -ProjectPath "C:\Path\To\FlowProof"
```

ערוך את `.shabi/project.yaml`, ואז מתוך הפרויקט:

```powershell
shabi validate
shabi project
shabi capabilities
shabi plan "הוסף Dashboard חדש"
```

## 5. כלל חשוב

אין להעתיק את `agents/`, `skills/`, `tools/` או `workflows/` לתוך הפרויקט. הפרויקט מחזיק רק context/config ייחודי; המוח נשאר מרכזי.

</div>
