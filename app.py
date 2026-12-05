
import os
import json
import sqlite3
from pathlib import Path
from uuid import uuid4
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    jsonify,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    send_from_directory,
    session,
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

import demo_data
from database import get_connection, initialize_database


# ============================================================
# APP CONFIGURATION
# ============================================================

load_dotenv()

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")

if not app.config["SECRET_KEY"]:
    raise RuntimeError(
        "SECRET_KEY is missing. Add a random SECRET_KEY to your .env file."
    )

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,
)

UPLOAD_FOLDER = Path(app.root_path) / "uploads"
UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)

app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf"}


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# ============================================================
# AUTHENTICATION HELPERS
# ============================================================

def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.")
            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped_view


def role_required(required_role):
    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in first.")
                return redirect(url_for("login"))

            if session.get("role") != required_role:
                flash("You do not have permission to access that page.")
                return redirect(url_for("dashboard"))

            return view(*args, **kwargs)

        return wrapped_view

    return decorator


# ============================================================
# PUBLIC PAGES
# ============================================================

@app.route("/")
@app.route("/home")
def home_page():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "healthy"})


# ============================================================
# REGISTRATION
# ============================================================

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    role = request.form.get("role", "").strip().lower()

    if not name or len(name) > 100:
        flash("Please enter a name of at most 100 characters.")
        return redirect(url_for("register"))

    if not email or len(email) > 254 or "@" not in email:
        flash("Please enter a valid email address.")
        return redirect(url_for("register"))

    if role not in ("student", "teacher"):
        flash("Please select a valid role.")
        return redirect(url_for("register"))

    if len(password) < 8:
        flash("Password must be at least 8 characters.")
        return redirect(url_for("register"))

    try:
        with get_connection() as connection:
            connection.execute(
                """
                INSERT INTO users (name, email, password_hash, role)
                VALUES (?, ?, ?, ?)
                """,
                (
                    name,
                    email,
                    generate_password_hash(password),
                    role,
                ),
            )

    except sqlite3.IntegrityError:
        flash("An account with this email already exists.")
        return redirect(url_for("register"))

    flash("Account created successfully. Please log in.")
    return redirect(url_for("login"))


# ============================================================
# LOGIN AND LOGOUT
# ============================================================

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    with get_connection() as connection:
        user = connection.execute(
            """
            SELECT id, name, email, password_hash, role
            FROM users
            WHERE email = ?
            """,
            (email,),
        ).fetchone()

    if user is None or not check_password_hash(
        user["password_hash"], password
    ):
        flash("Invalid email or password.")
        return redirect(url_for("login"))

    session.clear()
    session["user_id"] = user["id"]
    session["name"] = user["name"]
    session["role"] = user["role"]

    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("login"))


# ============================================================
# DASHBOARD REDIRECT
# ============================================================

@app.route("/dashboard")
@login_required
def dashboard():
    if session["role"] == "teacher":
        return redirect(url_for("teacher_dashboard"))

    return redirect(url_for("student_dashboard"))


# ============================================================
# TEACHER DASHBOARD
# ============================================================

@app.route("/teacher")
@role_required("teacher")
def teacher_dashboard():
    with get_connection() as connection:
        exams = connection.execute(
            """
            SELECT id, title, subject, total_marks, exam_mode
            FROM exams
            WHERE teacher_id = ?
            ORDER BY id DESC
            """,
            (session["user_id"],),
        ).fetchall()

    return render_template(
        "teacher_dashboard.html",
        name=session["name"],
        exams=exams,
    )


# ============================================================
# STUDENT DASHBOARD
# ============================================================

@app.route("/student")
@role_required("student")
def student_dashboard():
    with get_connection() as connection:
        exams = connection.execute(
            """
            SELECT e.id, e.title, e.subject, e.total_marks, e.exam_mode,
                   u.name AS teacher_name,
                   COUNT(DISTINCT q.id) AS question_count,
                   s.id AS submission_id, s.status,
                   s.total_marks_awarded
            FROM exams e
            JOIN users u ON u.id = e.teacher_id
            LEFT JOIN questions q ON q.exam_id = e.id
            LEFT JOIN submissions s
              ON s.exam_id = e.id AND s.student_id = ?
            GROUP BY e.id, e.title, e.subject, e.total_marks, e.exam_mode,
                     u.name, s.id, s.status, s.total_marks_awarded
            ORDER BY e.id DESC
            """,
            (session["user_id"],),
        ).fetchall()

    return render_template(
        "student_dashboard.html", name=session["name"], exams=exams
    )


@app.route("/student/exams/<int:exam_id>", methods=["GET", "POST"])
@role_required("student")
def take_exam(exam_id):
    with get_connection() as connection:
        exam = connection.execute(
            """
            SELECT id, title, subject, total_marks, exam_mode
            FROM exams WHERE id = ?
            """,
            (exam_id,),
        ).fetchone()
        if exam is None:
            flash("Exam not found.")
            return redirect(url_for("student_dashboard"))

        questions = connection.execute(
            """
            SELECT id, question_text, question_type, marks, answer_key, options_json
            FROM questions WHERE exam_id = ? ORDER BY id
            """,
            (exam_id,),
        ).fetchall()

        existing = connection.execute(
            """
            SELECT id FROM submissions
            WHERE exam_id = ? AND student_id = ?
            """,
            (exam_id, session["user_id"]),
        ).fetchone()

    if existing:
        flash("You have already submitted this exam.")
        return redirect(url_for("student_result", submission_id=existing["id"]))

    if not questions:
        flash("This exam does not have any questions yet.")
        return redirect(url_for("student_dashboard"))

    if exam["exam_mode"] == "handwritten":
        return handle_handwritten_exam(exam, questions)

    if request.method == "GET":
        parsed_questions = []
        for row in questions:
            item = dict(row)
            item.pop("answer_key", None)  # never send answers to the student
            try:
                item["options"] = json.loads(item["options_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                item["options"] = {}
            parsed_questions.append(item)
        demo_answers = {}
        if exam["exam_mode"] == "typed":
            results = demo_data.typed_results()
            for index, item in enumerate(parsed_questions):
                if index < len(results):
                    demo_answers[item["id"]] = results[index]["student_answer"]
        return render_template(
            "take_exam.html",
            exam=exam,
            questions=parsed_questions,
            demo_answers=demo_answers,
        )

    answers = {}
    for question in questions:
        raw_answer = request.form.get(f"answer_{question['id']}", "")
        answer = raw_answer.strip()
        if not answer:
            flash("Please answer every question before submitting.")
            return redirect(url_for("take_exam", exam_id=exam_id))
        answers[question["id"]] = answer

    if exam["exam_mode"] == "typed":
        return save_typed_submission(exam, questions, answers)

    total_awarded = 0.0
    needs_review = False
    evaluated = []

    for question in questions:
        answer = answers[question["id"]]
        if question["question_type"] == "mcq":
            correct = answer.strip().upper()
            is_correct = correct == str(question["answer_key"]).strip().upper()
            awarded = float(question["marks"]) if is_correct else 0.0
            feedback = "Correct answer." if is_correct else "Incorrect answer."
            review = 0
        else:
            normalize = lambda value: " ".join(value.casefold().split())
            is_correct = normalize(answer) == normalize(question["answer_key"])
            awarded = float(question["marks"]) if is_correct else 0.0
            feedback = (
                "Exact match with the reference answer."
                if is_correct
                else "Flagged for teacher review; descriptive answers are not AI-graded."
            )
            review = 0 if is_correct else 1
            if review:
                needs_review = True

        total_awarded += awarded
        evaluated.append(
            (question["id"], answer, awarded, feedback, review)
        )

    status = "review_required" if needs_review else "evaluated"

    try:
        with get_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO submissions
                    (exam_id, student_id, file_path, status, total_marks_awarded)
                VALUES (?, ?, 'typed_submission', ?, ?)
                """,
                (exam_id, session["user_id"], status, total_awarded),
            )
            submission_id = cursor.lastrowid

            for question_id, answer, awarded, feedback, review in evaluated:
                connection.execute(
                    """
                    INSERT INTO evaluated_answers
                    (submission_id, question_id, extracted_text,
                     marks_awarded, feedback, needs_review)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (submission_id, question_id, answer, awarded, feedback, review),
                )
    except sqlite3.IntegrityError:
        flash("Your submission has already been recorded.")
        return redirect(url_for("student_dashboard"))

    flash("Your answers have been submitted.")
    return redirect(url_for("student_result", submission_id=submission_id))


@app.route("/student/results/<int:submission_id>")
@role_required("student")
def student_result(submission_id):
    with get_connection() as connection:
        submission = connection.execute(
            """
            SELECT s.id, s.status, s.total_marks_awarded, s.submitted_at,
                   s.overall_feedback,
                   e.title, e.subject, e.total_marks, e.exam_mode
            FROM submissions s
            JOIN exams e ON e.id = s.exam_id
            WHERE s.id = ? AND s.student_id = ?
            """,
            (submission_id, session["user_id"]),
        ).fetchone()

        if submission is None:
            flash("Result not found.")
            return redirect(url_for("student_dashboard"))

        answers = connection.execute(
            """
            SELECT q.question_text, q.question_type, q.marks,
                   ea.extracted_text, ea.marks_awarded,
                   ea.feedback, ea.needs_review
            FROM evaluated_answers ea
            JOIN questions q ON q.id = ea.question_id
            WHERE ea.submission_id = ?
            ORDER BY q.id
            """,
            (submission_id,),
        ).fetchall()

        images = connection.execute(
            """
            SELECT stored_name, original_name
            FROM submission_images
            WHERE submission_id = ?
            ORDER BY id
            """,
            (submission_id,),
        ).fetchall()

    fresh = session.get("just_submitted") == submission_id
    if fresh:
        session.pop("just_submitted", None)

    summary = None
    if submission["exam_mode"] == "typed":
        evaluated_count = sum(1 for row in answers if not row["needs_review"])
        maximum = float(submission["total_marks"] or 0)
        obtained = submission["total_marks_awarded"]
        percentage = None
        if obtained is not None and maximum > 0:
            percentage = f"{float(obtained) / maximum * 100:.1f}".rstrip("0").rstrip(".")
        summary = {
            "total_questions": len(answers),
            "evaluated": evaluated_count,
            "percentage": percentage,
            "complete": evaluated_count == len(answers) and len(answers) > 0,
        }

    return render_template(
        "student_result.html",
        submission=submission,
        answers=answers,
        images=images,
        summary=summary,
        fresh=fresh,
    )


# ============================================================
# MY EXAMS
# ============================================================

@app.route("/teacher/exams")
@role_required("teacher")
def my_exams():
    with get_connection() as connection:
        exams = connection.execute(
            """
            SELECT
                e.id,
                e.title,
                e.subject,
                e.total_marks,
                e.exam_mode,
                COUNT(q.id) AS question_count
            FROM exams e
            LEFT JOIN questions q ON q.exam_id = e.id
            WHERE e.teacher_id = ?
            GROUP BY e.id, e.title, e.subject, e.total_marks, e.exam_mode
            ORDER BY e.id DESC
            """,
            (session["user_id"],),
        ).fetchall()

    return render_template("my_exams.html", exams=exams)


# ============================================================
# EXAM DETAILS AND STUDENT SUBMISSIONS
# ============================================================

@app.route("/teacher/exams/<int:exam_id>")
@role_required("teacher")
def exam_details(exam_id):
    with get_connection() as connection:
        exam = connection.execute(
            """
            SELECT id, title, subject, total_marks, exam_mode
            FROM exams
            WHERE id = ? AND teacher_id = ?
            """,
            (exam_id, session["user_id"]),
        ).fetchone()

        if exam is None:
            flash("Exam not found.")
            return redirect(url_for("my_exams"))

        rows = connection.execute(
            """
            SELECT
                question_text,
                question_type,
                marks,
                answer_key,
                options_json,
                marking_rubric
            FROM questions
            WHERE exam_id = ?
            ORDER BY id ASC
            """,
            (exam_id,),
        ).fetchall()

        submissions = connection.execute(
            """
            SELECT
                s.id,
                s.file_path,
                s.status,
                s.total_marks_awarded,
                s.submitted_at,
                u.name AS student_name,
                u.email AS student_email
            FROM submissions s
            JOIN users u ON u.id = s.student_id
            WHERE s.exam_id = ?
            ORDER BY s.submitted_at DESC
            """,
            (exam_id,),
        ).fetchall()

    questions = []

    for row in rows:
        question = dict(row)

        try:
            question["options_json"] = (
                json.loads(question["options_json"])
                if question["options_json"]
                else {}
            )
        except (json.JSONDecodeError, TypeError):
            question["options_json"] = {}

        questions.append(question)

    return render_template(
        "exam_details.html",
        exam=exam,
        questions=questions,
        submissions=submissions,
    )


# ============================================================
# CREATE EXAM
# ============================================================

@app.route("/teacher/create-exam", methods=["GET", "POST"])
@role_required("teacher")
def create_exam():
    if request.method == "GET":
        return render_template(
            "create_exam.html", samples=demo_data.create_exam_samples()
        )

    exam_mode = request.form.get("exam_mode", "standard").strip().lower()
    if exam_mode not in ("standard", "typed", "handwritten"):
        flash("Please choose a valid exam type.")
        return redirect(url_for("create_exam"))

    title = request.form.get("title", "").strip()
    subject = request.form.get("subject", "").strip()

    try:
        total_marks = float(request.form.get("total_marks", "0"))
    except (TypeError, ValueError):
        flash("Please enter valid total marks.")
        return redirect(url_for("create_exam"))

    if (
        not title
        or len(title) > 150
        or not subject
        or len(subject) > 100
        or not (0 < total_marks <= 10000)
    ):
        flash("Please enter valid exam details.")
        return redirect(url_for("create_exam"))

    types = request.form.getlist("question_type")
    texts = request.form.getlist("question_text")
    marks_values = request.form.getlist("marks")

    if not texts or not (len(types) == len(texts) == len(marks_values)):
        flash("Please add at least one complete question.")
        return redirect(url_for("create_exam"))

    option_lists = {
        letter: request.form.getlist(f"option_{letter.lower()}")
        for letter in ("A", "B", "C", "D")
    }
    correct_options = request.form.getlist("correct_option")
    answers = request.form.getlist("answer_key")
    rubrics = request.form.getlist("marking_rubric")

    questions = []
    total_question_marks = 0
    mcq_index = 0
    descriptive_index = 0

    for i, (q_type, text, mark_value) in enumerate(
        zip(types, texts, marks_values), start=1
    ):
        text = text.strip()

        try:
            marks = float(mark_value)
        except (TypeError, ValueError):
            flash(f"Invalid marks for question {i}.")
            return redirect(url_for("create_exam"))

        if not text or len(text) > 10000 or not (0 < marks <= total_marks):
            flash(f"Please check question {i} and its marks.")
            return redirect(url_for("create_exam"))

        if exam_mode != "standard" and q_type != "descriptive":
            flash("Typed and handwritten exams can only contain descriptive questions.")
            return redirect(url_for("create_exam"))

        question = {
            "type": q_type,
            "text": text,
            "marks": marks,
            "answer_key": "",
            "options_json": None,
            "rubric": None,
        }

        if q_type == "mcq":
            if any(
                mcq_index >= len(option_lists[letter])
                for letter in ("A", "B", "C", "D")
            ):
                flash(f"Please complete all options for question {i}.")
                return redirect(url_for("create_exam"))

            options = {
                letter: option_lists[letter][mcq_index].strip()
                for letter in ("A", "B", "C", "D")
            }

            if any(not value for value in options.values()):
                flash(f"Please complete all options for question {i}.")
                return redirect(url_for("create_exam"))

            if mcq_index >= len(correct_options):
                flash(f"Please select the correct answer for question {i}.")
                return redirect(url_for("create_exam"))

            correct = correct_options[mcq_index]
            if correct not in options:
                flash(f"Invalid correct option for question {i}.")
                return redirect(url_for("create_exam"))

            question["answer_key"] = correct
            question["options_json"] = json.dumps(options)
            mcq_index += 1

        elif q_type == "descriptive" and exam_mode == "handwritten":
            # Handwritten exams are marked by the teacher after the student
            # confirms the converted text, so no model answer is required.
            question["answer_key"] = ""

        elif q_type == "descriptive":
            if descriptive_index >= len(answers):
                flash(f"Please enter the reference answer for question {i}.")
                return redirect(url_for("create_exam"))

            answer = answers[descriptive_index].strip()
            rubric = (
                rubrics[descriptive_index].strip()
                if descriptive_index < len(rubrics)
                else ""
            )

            if not answer or len(answer) > 20000 or len(rubric) > 10000:
                flash(f"Please check the reference answer for question {i}.")
                return redirect(url_for("create_exam"))

            question["answer_key"] = answer
            question["rubric"] = rubric or None
            descriptive_index += 1

        else:
            flash(f"Invalid question type for question {i}.")
            return redirect(url_for("create_exam"))

        total_question_marks += marks
        questions.append(question)

    if (
        mcq_index != len(correct_options)
        or descriptive_index != len(answers)
    ):
        flash("Please check your question answers.")
        return redirect(url_for("create_exam"))

    if abs(total_question_marks - total_marks) > 0.001:
        flash("Question marks must add up to the exam total.")
        return redirect(url_for("create_exam"))

    try:
        with get_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO exams
                    (title, subject, teacher_id, total_marks, exam_mode)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title, subject, session["user_id"], total_marks, exam_mode),
            )

            exam_id = cursor.lastrowid

            for question in questions:
                connection.execute(
                    """
                    INSERT INTO questions (
                        exam_id, question_text, question_type, marks,
                        answer_key, options_json, marking_rubric
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        exam_id,
                        question["text"],
                        question["type"],
                        question["marks"],
                        question["answer_key"],
                        question["options_json"],
                        question["rubric"],
                    ),
                )

    except sqlite3.Error:
        app.logger.exception("Failed to save exam")
        flash("Could not save the exam. Please try again.")
        return redirect(url_for("create_exam"))

    flash("Exam and answer keys saved successfully.")
    return redirect(url_for("my_exams"))

# ============================================================
# UPLOAD ANSWER SHEET
# ============================================================

@app.route(
    "/teacher/exams/<int:exam_id>/upload",
    methods=["GET", "POST"],
)
@role_required("teacher")
def upload_answer_sheet(exam_id):
    with get_connection() as connection:
        exam = connection.execute(
            """
            SELECT id, title, subject
            FROM exams
            WHERE id = ? AND teacher_id = ?
            """,
            (exam_id, session["user_id"]),
        ).fetchone()

    if exam is None:
        flash("Exam not found.")
        return redirect(url_for("my_exams"))

    if request.method == "GET":
        return render_template("upload_answer_sheet.html", exam=exam)

    student_email = (
        request.form.get("student_email", "").strip().lower()
    )
    uploaded_file = request.files.get("answer_sheet")

    if (
        not student_email
        or len(student_email) > 254
        or "@" not in student_email
    ):
        flash("Enter the student's registered email address.")
        return redirect(
            url_for("upload_answer_sheet", exam_id=exam_id)
        )

    if not uploaded_file or not uploaded_file.filename:
        flash("Please choose an answer-sheet file.")
        return redirect(
            url_for("upload_answer_sheet", exam_id=exam_id)
        )

    original_filename = secure_filename(uploaded_file.filename)

    if not original_filename or not allowed_file(original_filename):
        flash("Upload a PDF, PNG, JPG, JPEG, or WEBP file.")
        return redirect(
            url_for("upload_answer_sheet", exam_id=exam_id)
        )

    extension = original_filename.rsplit(".", 1)[1].lower()
    saved_filename = f"{uuid4().hex}.{extension}"
    destination = UPLOAD_FOLDER / saved_filename

    with get_connection() as connection:
        student = connection.execute(
            """
            SELECT id
            FROM users
            WHERE email = ? AND role = 'student'
            """,
            (student_email,),
        ).fetchone()

        if student is None:
            flash("No student account found for that email.")
            return redirect(
                url_for("upload_answer_sheet", exam_id=exam_id)
            )

        existing = connection.execute(
            """
            SELECT id
            FROM submissions
            WHERE exam_id = ? AND student_id = ?
            """,
            (exam_id, student["id"]),
        ).fetchone()

        if existing:
            flash(
                "This student already has a submission for this exam."
            )
            return redirect(
                url_for("upload_answer_sheet", exam_id=exam_id)
            )

        try:
            uploaded_file.save(destination)

            connection.execute(
                """
                INSERT INTO submissions (
                    exam_id, student_id, file_path, status
                )
                VALUES (?, ?, ?, 'uploaded')
                """,
                (exam_id, student["id"], saved_filename),
            )

        except sqlite3.IntegrityError:
            destination.unlink(missing_ok=True)
            flash(
                "A submission already exists for this student and exam."
            )
            return redirect(
                url_for("upload_answer_sheet", exam_id=exam_id)
            )

        except Exception:
            destination.unlink(missing_ok=True)
            app.logger.exception("Failed to save answer-sheet submission")
            flash("Could not save the submission. Please try again.")
            return redirect(
                url_for("upload_answer_sheet", exam_id=exam_id)
            )

    flash("Answer sheet uploaded successfully!")
    return redirect(url_for("exam_details", exam_id=exam_id))


@app.route("/teacher/submissions/<int:submission_id>", methods=["GET", "POST"])
@role_required("teacher")
def review_submission(submission_id):
    with get_connection() as connection:
        submission = connection.execute(
            """
            SELECT s.id, s.status, s.total_marks_awarded, s.submitted_at,
                   e.id AS exam_id, e.title, e.total_marks, e.exam_mode,
                   u.name AS student_name, u.email AS student_email
            FROM submissions s
            JOIN exams e ON e.id = s.exam_id
            JOIN users u ON u.id = s.student_id
            WHERE s.id = ? AND e.teacher_id = ?
            """,
            (submission_id, session["user_id"]),
        ).fetchone()

        if submission is None:
            flash("Submission not found.")
            return redirect(url_for("teacher_results"))

        if request.method == "POST":
            rows = connection.execute(
                """
                SELECT ea.id, q.marks
                FROM evaluated_answers ea
                JOIN questions q ON q.id = ea.question_id
                WHERE ea.submission_id = ?
                """,
                (submission_id,),
            ).fetchall()

            new_total = 0.0
            for row in rows:
                try:
                    awarded = float(request.form.get(f"marks_{row['id']}", ""))
                except (TypeError, ValueError):
                    flash("Enter a valid mark for every answer.")
                    return redirect(url_for("review_submission", submission_id=submission_id))
                if awarded < 0 or awarded > float(row["marks"]):
                    flash("Marks must be between zero and the question's maximum marks.")
                    return redirect(url_for("review_submission", submission_id=submission_id))
                new_total += awarded
                connection.execute(
                    """
                    UPDATE evaluated_answers
                    SET marks_awarded = ?, needs_review = 0,
                        feedback = 'Reviewed and confirmed by teacher.'
                    WHERE id = ?
                    """,
                    (awarded, row["id"]),
                )

            connection.execute(
                """
                UPDATE submissions
                SET total_marks_awarded = ?, status = 'evaluated',
                    overall_feedback = NULL
                WHERE id = ?
                """,
                (new_total, submission_id),
            )
            flash("Review saved and final marks updated.")
            return redirect(url_for("review_submission", submission_id=submission_id))

        answers = connection.execute(
            """
            SELECT ea.id, ea.extracted_text, ea.marks_awarded,
                   ea.feedback, ea.needs_review,
                   q.question_text, q.question_type, q.marks
            FROM evaluated_answers ea
            JOIN questions q ON q.id = ea.question_id
            WHERE ea.submission_id = ?
            ORDER BY q.id
            """,
            (submission_id,),
        ).fetchall()

        images = connection.execute(
            """
            SELECT stored_name, original_name
            FROM submission_images
            WHERE submission_id = ?
            ORDER BY id
            """,
            (submission_id,),
        ).fetchall()

    return render_template(
        "teacher_submission_detail.html",
        submission=submission,
        answers=answers,
        images=images,
    )


# ============================================================
# HANDLE FILES THAT EXCEED THE UPLOAD LIMIT
# ============================================================

@app.errorhandler(413)
def file_too_large(error):
    flash("The file is too large. The maximum upload size is 10 MB.")
    if session.get("role") == "student":
        return redirect(url_for("student_dashboard"))
    return redirect(url_for("my_exams"))


# ============================================================
# TYPED ANSWER EXAMINATION (simulated AI evaluation)
#
# No AI service is called. Marks and feedback come from the
# predefined sample results in demo_data/demo_data.json.
# ============================================================

def save_typed_submission(exam, questions, answers):
    results = demo_data.typed_results()
    rows = []
    total = 0.0
    all_evaluated = True

    for index, question in enumerate(questions):
        result = results[index] if index < len(results) else None

        if result and float(question["marks"]) == float(result["max_marks"]):
            awarded = float(result["marks"])
            feedback = result["feedback"]
            review = 0
            total += awarded
        else:
            awarded = None
            feedback = (
                "No predefined AI evaluation is available for this "
                "question. Awaiting teacher marking."
            )
            review = 1
            all_evaluated = False

        rows.append(
            (question["id"], answers[question["id"]], awarded, feedback, review)
        )

    status = "evaluated" if all_evaluated else "review_required"
    total_value = total if all_evaluated else None
    overall = demo_data.typed_overall_feedback() if all_evaluated else None

    try:
        with get_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO submissions
                    (exam_id, student_id, file_path, status,
                     total_marks_awarded, overall_feedback)
                VALUES (?, ?, 'typed_submission', ?, ?, ?)
                """,
                (exam["id"], session["user_id"], status, total_value, overall),
            )
            submission_id = cursor.lastrowid

            for question_id, answer, awarded, feedback, review in rows:
                connection.execute(
                    """
                    INSERT INTO evaluated_answers
                        (submission_id, question_id, extracted_text,
                         marks_awarded, feedback, needs_review)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (submission_id, question_id, answer, awarded, feedback, review),
                )
    except sqlite3.IntegrityError:
        flash("Your submission has already been recorded.")
        return redirect(url_for("student_dashboard"))

    session["just_submitted"] = submission_id
    flash("Your answers have been submitted for AI evaluation.")
    return redirect(url_for("student_result", submission_id=submission_id))


# ============================================================
# HANDWRITTEN ANSWER EXAMINATION (simulated text extraction)
#
# No OCR is performed. When the sample answer sheet is uploaded, the
# predefined converted text from demo_data/demo_data.json is shown.
# ============================================================

MAX_HANDWRITTEN_PHOTOS = 10


def _remove_pending_photos(exam_id):
    pending = session.get("hw_pending", {})
    for item in pending.pop(str(exam_id), []):
        (UPLOAD_FOLDER / item["stored"]).unlink(missing_ok=True)
    session["hw_pending"] = pending


def _converted_sections(questions):
    converted = demo_data.handwritten_answers()
    sections = []
    for index, question in enumerate(questions):
        text = converted[index]["converted_answer"] if index < len(converted) else ""
        sections.append(
            {
                "id": question["id"],
                "number": index + 1,
                "question": question["question_text"],
                "marks": question["marks"],
                "text": text,
            }
        )
    return sections


def handle_handwritten_exam(exam, questions):
    exam_id = exam["id"]
    key = str(exam_id)
    exam_url = url_for("take_exam", exam_id=exam_id)

    if request.method == "GET":
        pending = session.get("hw_pending", {}).get(key)
        if request.args.get("stage") == "review" and pending:
            fresh = session.get("hw_fresh") == exam_id
            if fresh:
                session.pop("hw_fresh", None)
            return render_template(
                "take_handwritten.html",
                exam=exam,
                stage="review",
                photos=pending,
                sections=_converted_sections(questions),
                sample=demo_data.handwritten_sample(),
                fresh=fresh,
            )
        return render_template(
            "take_handwritten.html",
            exam=exam,
            stage="upload",
            questions=questions,
            max_photos=MAX_HANDWRITTEN_PHOTOS,
        )

    action = request.form.get("action", "")

    if action == "upload":
        files = [f for f in request.files.getlist("photos") if f and f.filename]

        if not files:
            flash("Please choose at least one photograph of your answer sheet.")
            return redirect(exam_url)

        if len(files) > MAX_HANDWRITTEN_PHOTOS:
            flash(f"You can upload at most {MAX_HANDWRITTEN_PHOTOS} photographs.")
            return redirect(exam_url)

        for item in files:
            name = secure_filename(item.filename)
            if not name or not allowed_file(name):
                flash("Upload PNG, JPG, JPEG, WEBP or PDF files only.")
                return redirect(exam_url)

        _remove_pending_photos(exam_id)

        saved = []
        recognised = False
        try:
            for item in files:
                original = secure_filename(item.filename)
                file_hash = demo_data.hash_stream(item.stream)
                if demo_data.is_handwritten_sample(original, file_hash):
                    recognised = True
                extension = original.rsplit(".", 1)[1].lower()
                stored = f"{uuid4().hex}.{extension}"
                item.save(UPLOAD_FOLDER / stored)
                saved.append({"stored": stored, "original": original})
        except Exception:
            for item in saved:
                (UPLOAD_FOLDER / item["stored"]).unlink(missing_ok=True)
            app.logger.exception("Failed to save handwritten photographs")
            flash("Could not save your photographs. Please try again.")
            return redirect(exam_url)

        if not recognised:
            for item in saved:
                (UPLOAD_FOLDER / item["stored"]).unlink(missing_ok=True)
            flash(
                "Text extraction is only available for the provided sample "
                "answer sheet in this demo. Please upload that sheet."
            )
            return redirect(exam_url)

        pending = session.get("hw_pending", {})
        pending[key] = saved
        session["hw_pending"] = pending
        session["hw_fresh"] = exam_id
        return redirect(exam_url + "?stage=review")

    if action == "restart":
        _remove_pending_photos(exam_id)
        return redirect(exam_url)

    if action == "submit":
        pending = session.get("hw_pending", {}).get(key)
        if not pending or any(
            not (UPLOAD_FOLDER / item["stored"]).exists() for item in pending
        ):
            flash("Please upload your answer sheet again.")
            return redirect(exam_url)

        texts = {}
        for question in questions:
            text = request.form.get(f"converted_{question['id']}", "").strip()
            if len(text) > 20000:
                flash("One of the converted answers is too long.")
                return redirect(exam_url + "?stage=review")
            texts[question["id"]] = text

        if not any(texts.values()):
            flash("The converted text is empty. Please check it before submitting.")
            return redirect(exam_url + "?stage=review")

        try:
            with get_connection() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO submissions
                        (exam_id, student_id, file_path, status,
                         total_marks_awarded)
                    VALUES (?, ?, 'handwritten_submission',
                            'review_required', NULL)
                    """,
                    (exam_id, session["user_id"]),
                )
                submission_id = cursor.lastrowid

                for item in pending:
                    connection.execute(
                        """
                        INSERT INTO submission_images
                            (submission_id, stored_name, original_name)
                        VALUES (?, ?, ?)
                        """,
                        (submission_id, item["stored"], item["original"]),
                    )

                for question in questions:
                    connection.execute(
                        """
                        INSERT INTO evaluated_answers
                            (submission_id, question_id, extracted_text,
                             marks_awarded, feedback, needs_review)
                        VALUES (?, ?, ?, NULL, ?, 1)
                        """,
                        (
                            submission_id,
                            question["id"],
                            texts[question["id"]],
                            "Converted text confirmed by the student. "
                            "Awaiting teacher marking.",
                        ),
                    )
        except sqlite3.IntegrityError:
            flash("Your submission has already been recorded.")
            return redirect(url_for("student_dashboard"))

        pending_all = session.get("hw_pending", {})
        pending_all.pop(key, None)
        session["hw_pending"] = pending_all
        session["just_submitted"] = submission_id
        flash("Your answer sheet has been submitted.")
        return redirect(url_for("student_result", submission_id=submission_id))

    flash("Unknown action.")
    return redirect(exam_url)


# ============================================================
# UPLOADED PHOTOGRAPHS (owner student and exam teacher only)
# ============================================================

@app.route("/files/<path:filename>")
@login_required
def serve_upload(filename):
    if secure_filename(filename) != filename:
        abort(404)

    allowed = False

    if session.get("role") == "student":
        pending = session.get("hw_pending", {})
        allowed = any(
            item["stored"] == filename
            for items in pending.values()
            for item in items
        )

    if not allowed:
        with get_connection() as connection:
            row = connection.execute(
                """
                SELECT s.student_id, e.teacher_id
                FROM submission_images si
                JOIN submissions s ON s.id = si.submission_id
                JOIN exams e ON e.id = s.exam_id
                WHERE si.stored_name = ?
                """,
                (filename,),
            ).fetchone()

        if row is not None:
            if session.get("role") == "student":
                allowed = row["student_id"] == session["user_id"]
            else:
                allowed = row["teacher_id"] == session["user_id"]

    if not allowed:
        abort(404)

    return send_from_directory(UPLOAD_FOLDER, filename)


# ============================================================
# TEACHER RESULTS
# ============================================================

@app.route("/teacher/results")
@role_required("teacher")
def teacher_results():
    with get_connection() as connection:
        submissions = connection.execute(
            """
            SELECT s.id, s.status, s.total_marks_awarded, s.submitted_at,
                   e.title AS exam_title, e.total_marks,
                   u.name AS student_name, u.email AS student_email
            FROM submissions s
            JOIN exams e ON e.id = s.exam_id
            JOIN users u ON u.id = s.student_id
            WHERE e.teacher_id = ?
            ORDER BY s.submitted_at DESC
            """,
            (session["user_id"],),
        ).fetchall()
    return render_template("teacher_results.html", submissions=submissions)


# ============================================================
# START APPLICATION
# ============================================================

if __name__ == "__main__":
    initialize_database()
    app.run(debug=True)
