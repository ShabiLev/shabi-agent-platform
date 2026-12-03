<div dir="rtl">

# Project Adapter — מדריך

בכל פרויקט צור `.shabi/project.yaml` והתחל מ-`templates/project.yaml`.

- `project`: זהות וסוג.
- `platform.version`: גרסת הפלטפורמה.
- `technology`: stack.
- `capabilities`: סוגי עבודה רלוונטיים.
- `tools`: כלים זמינים/מורשים.
- `quality`: QA requirements.
- `release`: Release requirements.
- `flowproof`: האם FlowProof מופעל כ-Gate עצמאי.
- `verification.enabledChecks`: מזהי בדיקות מהימנים מתוך `verification/registry.yaml`.
  אין להגדיר command או argv בתוך ה-Project Adapter.

בדיקה:

```powershell
shabi validate
shabi verify --repo .
```

</div>
