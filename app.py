import json
import os
import secrets
from flask import Flask, jsonify, make_response, redirect, render_template, request, url_for

DATA_FILE = r"C:\Users\wubne\Desktop\project_challenge_smoothstack\data.json"


class Question:
    def __init__(self, text, options, answer, question_number=None):
        self.text = text
        self.options = options if isinstance(options, dict) else {}
        self.question_number = question_number

        if isinstance(answer, list):
            self.correct_answers = [str(a).strip() for a in answer if str(a).strip()]
        elif answer is None:
            self.correct_answers = []
        else:
            self.correct_answers = [str(answer).strip()]

    @property
    def is_multi_select(self):
        return len(self.correct_answers) > 1

    def to_public_dict(self, index):
        return {
            "id": index,
            "question_number": self.question_number if self.question_number is not None else index,
            "question": self.text,
            "options": self.options,
            "multi_select": self.is_multi_select,
        }

    def to_dict(self, include_answer=True):
        payload = {
            "question_number": self.question_number,
            "question": self.text,
            "options": self.options,
        }
        if include_answer:
            payload["answer"] = (
                self.correct_answers
                if len(self.correct_answers) > 1
                else (self.correct_answers[0] if self.correct_answers else "")
            )
        return payload


class QuizEngine:
    def __init__(self, data_file=DATA_FILE):
        self.data_file = data_file
        self.questions = []
        self._last_mtime = None
        self.last_error = None
        self.load_questions(force=True)

    def load_questions(self, force=False):
        try:
            if not os.path.exists(self.data_file):
                self.questions = []
                self._last_mtime = None
                self.last_error = f"Data file not found: {self.data_file}"
                return

            current_mtime = os.path.getmtime(self.data_file)
            if not force and self._last_mtime is not None and current_mtime == self._last_mtime:
                return

            with open(self.data_file, "r", encoding="utf-8-sig") as handle:
                raw_items = json.load(handle)

            if not isinstance(raw_items, list):
                raise ValueError("data.json must contain a top-level JSON list of questions.")

            loaded = []
            for idx, item in enumerate(raw_items, start=1):
                if not isinstance(item, dict):
                    continue
                q_text = str(item.get("question", "")).strip()
                q_options = item.get("options", {})
                q_answer = item.get("answer", "")
                q_num = item.get("question_number", idx)
                if q_text and isinstance(q_options, dict) and q_options:
                    loaded.append(Question(q_text, q_options, q_answer, question_number=q_num))

            self.questions = loaded
            self._last_mtime = current_mtime
            self.last_error = None
        except Exception as exc:
            self.last_error = f"Failed to load {self.data_file}: {exc}"

    def add_question(self, text, options, answer):
        self.load_questions(force=True)
        next_num = len(self.questions) + 1
        self.questions.append(Question(text, options, answer, question_number=next_num))
        with open(self.data_file, "w", encoding="utf-8") as handle:
            json.dump(
                [q.to_dict(include_answer=True) for q in self.questions],
                handle,
                indent=2,
                ensure_ascii=False,
            )
        self._last_mtime = os.path.getmtime(self.data_file)

    def _normalize_selection(self, raw_val):
        if raw_val is None:
            return []
        if isinstance(raw_val, list):
            return [str(v).strip() for v in raw_val if str(v).strip()]
        s = str(raw_val).strip()
        return [s] if s else []

    def _resolve_to_option_text(self, question, token):
        clean_token = str(token).strip()
        if clean_token in question.options:
            return str(question.options[clean_token]).strip()
        for key, val in question.options.items():
            if str(val).strip().lower() == clean_token.lower():
                return str(val).strip()
        return clean_token

    def _resolve_expected_values(self, question):
        return {
            self._resolve_to_option_text(question, ans)
            for ans in question.correct_answers
            if str(ans).strip()
        }

    @staticmethod
    def get_grade(percentage):
        if percentage >= 90:
            return "A"
        if percentage >= 85:
            return "B"
        if percentage >= 75:
            return "C"
        if percentage >= 50:
            return "D"
        return "F"

    def grade_answers(self, submitted_map):
        self.load_questions()
        results = []
        correct_count = 0

        for idx, q in enumerate(self.questions, start=1):
            raw_choice = None
            if isinstance(submitted_map, dict):
                raw_choice = submitted_map.get(str(idx), submitted_map.get(idx))

            selected_list = self._normalize_selection(raw_choice)
            selected_texts = [
                self._resolve_to_option_text(q, sel) for sel in selected_list
            ]

            expected_texts = self._resolve_expected_values(q)
            is_correct = len(selected_texts) > 0 and set(selected_texts) == expected_texts
            if is_correct:
                correct_count += 1

            correct_display = []
            for ans in q.correct_answers:
                clean_ans = str(ans).strip()
                if clean_ans in q.options:
                    correct_display.append(f"{clean_ans}. {q.options[clean_ans]}")
                else:
                    matched_key = next(
                        (k for k, v in q.options.items() if str(v).strip().lower() == clean_ans.lower()),
                        None,
                    )
                    if matched_key is not None:
                        correct_display.append(f"{matched_key}. {q.options[matched_key]}")
                    else:
                        correct_display.append(clean_ans)

            results.append(
                {
                    "id": idx,
                    "question_number": q.question_number if q.question_number is not None else idx,
                    "question": q.text,
                    "selected": selected_texts,
                    "correct": is_correct,
                    "correct_answer": ", ".join(correct_display),
                }
            )

        total = len(self.questions)
        score_pct = round((correct_count / total) * 100, 1) if total > 0 else 0.0
        letter_grade = self.get_grade(score_pct)
        return {
            "score": correct_count,
            "total": total,
            "percentage": score_pct,
            "grade": letter_grade,
            "results": results,
        }


class QuizServer:
    def __init__(self, host="127.0.0.1", port=5055, data_file=DATA_FILE):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        template_dir = os.path.join(base_dir, "templates")

        self.host = host
        self.port = port
        self.app = Flask(__name__, template_folder=template_dir)
        self.app.config["TEMPLATES_AUTO_RELOAD"] = True
        self.engine = QuizEngine(data_file=data_file)
        self._reports = {}
        self._bind_routes()

    def _public_questions(self):
        self.engine.load_questions()
        return [q.to_public_dict(idx) for idx, q in enumerate(self.engine.questions, start=1)]

    def _bind_routes(self):
        @self.app.route("/")
        def home():
            questions = self._public_questions()
            response = make_response(
                render_template(
                    "index.html",
                    questions=questions,
                    load_error=self.engine.last_error,
                )
            )
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            return response

        @self.app.route("/results")
        def results_page():
            token = request.args.get("token", "").strip()
            report = self._reports.get(token)
            if not report:
                return redirect(url_for("home"))
            response = make_response(render_template("results.html", report=report))
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            return response

        @self.app.route("/examiner")
        def examiner_page():
            response = make_response(render_template("examiner.html"))
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            return response

        @self.app.route("/api/questions", methods=["GET"])
        def get_questions():
            questions = self._public_questions()
            return jsonify({"questions": questions, "error": self.engine.last_error})

        @self.app.route("/api/questions", methods=["POST"])
        def create_question():
            payload = request.get_json(silent=True) or {}
            text = str(payload.get("question", "")).strip()
            options = payload.get("options", {})
            answer = payload.get("answer", "")

            if not text:
                return jsonify({"error": "Question text is required."}), 400
            if not isinstance(options, dict) or not options:
                return jsonify({"error": "Options dictionary is required."}), 400
            cleaned_options = {
                str(k).strip(): str(v).strip()
                for k, v in options.items()
                if str(k).strip() and str(v).strip()
            }
            if len(cleaned_options) < 2:
                return jsonify({"error": "At least two non-empty options are required."}), 400
            if not answer or (isinstance(answer, list) and len(answer) == 0):
                return jsonify({"error": "Correct answer is required."}), 400

            self.engine.add_question(text, cleaned_options, answer)
            return jsonify({"status": "saved", "total_questions": len(self.engine.questions)}), 201

        @self.app.route("/api/submit", methods=["POST"])
        def submit_quiz():
            payload = request.get_json(silent=True) or {}
            answers = payload.get("answers", {})
            if not isinstance(answers, dict):
                return jsonify({"error": "Answers must be an object mapping question ID to selection."}), 400
            report = self.engine.grade_answers(answers)
            token = secrets.token_urlsafe(16)
            self._reports[token] = report
            report_with_url = dict(report)
            report_with_url["results_url"] = url_for("results_page", token=token)
            return jsonify(report_with_url)

    def run(self):
        self.app.run(host=self.host, port=self.port, debug=False)


if __name__ == "__main__":
    server = QuizServer(host="127.0.0.1", port=5055, data_file=DATA_FILE)
    server.run()