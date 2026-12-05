# Smart Eval

A Flask + SQLite exam portal with separate teacher and student workflows.

## Features

### Teacher
- Register and sign in as a teacher.
- Create exams with a title, subject, total marks, and MCQ/descriptive questions.
- Add four options and a correct option for each MCQ.
- Add a reference answer and optional marking rubric for descriptive questions.
- View submissions and results for exams created by that teacher.
- Review descriptive answers that do not exactly match the reference answer and save final marks.

### Student
- Register and sign in as a student.
- View exams created by teachers.
- Take an exam using MCQ choices and typed descriptive answers.
- Submit each exam once.
- View the score and answer-by-answer feedback.

## Evaluation behaviour

- MCQs are automatically marked by comparing the selected option with the teacher's answer key.
- Descriptive answers receive full marks only when their normalized text matches the reference answer (case-insensitive and whitespace-normalized).
- A non-matching descriptive answer receives zero provisional marks and is flagged for teacher review. This is exact matching, **not AI grading**.
- The teacher can review each submission and enter final marks.

## Run locally (Windows / VS Code)

1. Open this folder in VS Code.
2. Create and activate a virtual environment if you do not already have one:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Create a `.env` file in the project root containing a secret key:

   ```text
   SECRET_KEY=replace-this-with-a-long-random-secret
   ```

5. Start the app:

   ```powershell
   python app.py
   ```

6. Open http://127.0.0.1:5000

Keep the terminal running while using the app. The SQLite database is created automatically as `exam_scanner.db`. Do not delete that file if it contains accounts or exams you need.

## Notes

- The database and `.env` are excluded from Git by `.gitignore`.
- This version uses typed answers; it does not perform handwriting OCR.
- The legacy teacher file-upload route remains in the code for compatibility but is not part of the student exam workflow.

## Exam types

When creating an exam, the teacher chooses a type:

- **Standard**: MCQ and descriptive questions (unchanged).
- **Typed Answer Examination**: descriptive questions with model answers. Students type answers and see an AI Evaluation report (marks, feedback, status).
- **Handwritten Answer Examination**: students upload photographs of their handwritten sheet, review and optionally edit the "Converted Text", confirm, and submit. The teacher then reviews the photographs and awards marks.

### Demo data

The OCR and AI evaluation are **simulated**. No OCR or AI service is called. All converted text, marks and feedback come from `demo_data/demo_data.json`.

- The sample handwritten sheet is `demo_data/mini_project_demo.pdf`. An upload is recognised if its SHA-256 matches, or its file name contains a fragment listed under `filename_contains` in the JSON.
- On the Create Exam page, choose Typed or Handwritten and click **Load sample question paper** to fill the form.
- Typed evaluation results are applied by question order, and only when the question's marks equal the sample's maximum marks (5). Otherwise the answer is left for the teacher to mark.
