# Importing Files
import streamlit as st
from dotenv import load_dotenv
load_dotenv() #load all the nevironment variables
import os
from google import genai
from google.genai.types import HarmCategory, HarmBlockThreshold
from urllib.parse import urlparse, parse_qs
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import NoTranscriptFound
from reportlab.platypus import SimpleDocTemplate, Paragraph
from reportlab.lib.styles import getSampleStyleSheet
from pptx import Presentation
import json
import re   

# Extracting Api key from.env
api_key=os.getenv("GOOGLE_API_KEY")

#Notes prompt
prompt = """
You are a YouTube video summarizer and note generator.

First, analyze whether the transcript is educational or informative.

• If the transcript is educational:
  - Create well-structured study notes
  - Use clear section headings
  - Present points in bullet format
  - Use proper indentation for sub-points
  - Add spacing between sections for readability
  - Keep the summary within 250 words
  - Focus on key concepts, definitions, steps, and examples

• If the transcript is NOT educational:
  Respond with ONLY this one line:
  "⚠️ Only educational videos can be summarized."

Generate the output strictly from the transcript provided below:
"""



# Quiz prompt
quiz_prompt = """
You are an API that ONLY returns valid JSON.
Do NOT include explanations, markdown, or extra text.

Generate exactly 5 multiple choice questions from the notes below.

JSON format ONLY:

{
  "questions": [
    {
      "question": "Question text",
      "options": {
        "A": "Option A",
        "B": "Option B",
        "C": "Option C",
        "D": "Option D"
      },
      "answer": "A"
    }
  ]
}
"""


#Extract video transcript
def extract_transcript_details(url: str) -> str:
    """
    Takes a full YouTube video URL and returns the transcript text.
    English transcript is preferred; falls back to first available.
    """

    try:
        # -----------------------------
        # STEP 1: Extract video ID
        # -----------------------------
        parsed_url = urlparse(url)
        video_id = None

        if parsed_url.hostname in ("www.youtube.com", "youtube.com"):
            query_params = parse_qs(parsed_url.query)
            video_id = query_params.get("v", [None])[0]

        elif parsed_url.hostname == "youtu.be":
            video_id = parsed_url.path.lstrip("/")

        if not video_id:
            return "Invalid YouTube URL. Could not extract video ID."

        # -----------------------------
        # STEP 2: Extract transcript
        # -----------------------------
        ytt_api = YouTubeTranscriptApi()

        transcript_list_obj = ytt_api.list(video_id)

        try:
            # Prefer English transcript
            transcript_object = transcript_list_obj.find_transcript(['en'])
            fetched_transcript = transcript_object.fetch()

        except NoTranscriptFound:
            # Fallback to first available transcript
            first_transcript_object = next(iter(transcript_list_obj))
            fetched_transcript = first_transcript_object.fetch()

        if fetched_transcript:
            transcript_text = ' '.join([segment.text for segment in fetched_transcript])
            return transcript_text
        else:
            return "No usable transcript found."

    except NoTranscriptFound:
        return "No transcripts available for this video."

    except Exception as e:
        return f"Extraction error: {str(e)}"

# Making chunks and getting response from gemini
def transcript_to_gemini_output(
    transcript_text: str,
    api_key: str,
    model_name: str = "gemini-2.5-flash",
    prompt: str = "",
    output_language: str = "English",
    chunk_size: int = 3000
) -> str:

    client = genai.Client(api_key=api_key)

    def split_text_into_chunks(text, chunk_size, min_chunk_size=500):
        words = text.split()
        chunks = [" ".join(words[i:i + chunk_size]) for i in range(0, len(words), chunk_size)]
        if len(chunks) > 1 and len(chunks[-1].split()) < min_chunk_size:
            chunks[-2] += " " + chunks[-1]
            chunks.pop()
        return chunks

    transcript_chunks = split_text_into_chunks(transcript_text, chunk_size)

    combined_response = []
    previous_response = ""

    for chunk in transcript_chunks:

        if previous_response:
            context = (
                "The following text is a continuation.\n\n"
                f"Previous response:\n{previous_response}\n\n"
                "New text (do NOT repeat previous response):\n"
            )
        else:
            context = ""

        formatted_prompt = prompt.replace("[Language]", output_language)
        full_prompt = f"{context}{formatted_prompt}\n\n{chunk}"

        response = client.models.generate_content(
            model=model_name,
            contents=full_prompt
        )

        combined_response.append(response.text)
        previous_response = response.text

    return "\n\n".join(combined_response)

# FILE GENERATION FUNCTIONS
def notes_to_pdf(notes, file_path="notes.pdf"):
    doc = SimpleDocTemplate(file_path)
    styles = getSampleStyleSheet()
    story = [Paragraph(line, styles["Normal"]) for line in notes.split("\n")]
    doc.build(story)

def notes_to_ppt(notes, file_path="notes.pptx"):
    prs = Presentation()
    slides = notes.split("\n\n")

    for text in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "Notes"
        slide.placeholders[1].text = text[:900]

    prs.save(file_path)

#generate quiz
def generate_quiz(notes, api_key, model_name="gemini-2.5-flash"):
    client = genai.Client(api_key=api_key)

    response = client.models.generate_content(
        model=model_name,
        contents=quiz_prompt + "\n\nNOTES:\n" + notes
    )

    raw_text = response.text.strip()

    # 🔹 Extract JSON safely using regex
    match = re.search(r"\{[\s\S]*\}", raw_text)

    if not match:
        raise ValueError("Gemini did not return valid JSON.")

    json_text = match.group()

    try:
        return json.loads(json_text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON from Gemini:\n{json_text}") from e


# SESSION STATE INITIALIZATION
if "final_notes" not in st.session_state:
    st.session_state.final_notes = None

if "page" not in st.session_state:
    st.session_state.page = "notes"

if "quiz" not in st.session_state:
    st.session_state.quiz = None

if "answers" not in st.session_state:
    st.session_state.answers = {}

# =========================
# GLOBAL UI STYLES
# =========================
st.markdown("""
<style>
/* App Title */
.app-title {
    font-size: 48px;
    font-weight: 800;
    color: #ff4b4b;
    text-align: center;
}
.app-subtitle {
    font-size: 18px;
    text-align: center;
    color: #6c757d;
    margin-bottom: 30px;
}

/* Card */
.card {
    background-color: #ffffff;
    padding: 25px;
    border-radius: 16px;
    box-shadow: 0 8px 30px rgba(0,0,0,0.08);
    margin-bottom: 25px;
}

/* Notes */
.notes-box {
    background: #f9fafb;
    color: #111111;
    padding: 20px;
    border-radius: 14px;
    line-height: 1.7;
    font-size: 16px;
}


/* Buttons */
.stButton>button {
    background: linear-gradient(90deg, #ff4b4b, #ff7a18);
    color: white;
    border-radius: 12px;
    padding: 12px 22px;
    font-weight: 600;
    border: none;
}

.stButton>button:hover {
    background: linear-gradient(90deg, #ff4b4b, #ff7a18);
    color: white;
    transform: scale(1.03);
}


/* Quiz Card */
.quiz-card {
    background: #0f172a;   /* dark card */
    color: #ffffff;
    padding: 20px;
    border-radius: 14px;
    box-shadow: 0 5px 18px rgba(0,0,0,0.25);
    margin-bottom: 18px;
}

</style>
""", unsafe_allow_html=True)

#Streamlit code
if st.session_state.page == "notes":

    st.markdown('<div class="app-title">🎥 NoteTube AI</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="app-subtitle">Turn YouTube Videos into Smart Notes & Quizzes</div>',
        unsafe_allow_html=True
    )
    youtube_link = st.text_input(
        "🔗 Paste YouTube Video URL",
        placeholder="https://www.youtube.com/watch?v=..."
    )



    if youtube_link:
        parsed = urlparse(youtube_link)
        video_id = parse_qs(parsed.query).get("v", [None])[0] if "youtube" in parsed.netloc else parsed.path.lstrip("/")
        if video_id:
            st.image(f"https://img.youtube.com/vi/{video_id}/0.jpg", use_container_width=True)

    if st.button("Get Detailed Notes"):
        transcript_text = extract_transcript_details(youtube_link)

        if transcript_text:
            st.session_state.final_notes = transcript_to_gemini_output(
                transcript_text=transcript_text,
                api_key=api_key,
                model_name="gemini-2.5-flash",
                prompt=prompt,
                output_language="English",
                chunk_size=3000
            )
    # SHOW NOTES + BUTTONS ONLY AFTER GENERATION
    if st.session_state.final_notes:

        # ✅ 1. SHOW NOTES FIRST
        formatted_notes = st.session_state.final_notes.replace("\n", "<br>")

        st.markdown("## 📘 AI Generated Notes")
        st.markdown(
            f'<div class="notes-box">{formatted_notes}</div>',
            unsafe_allow_html=True
        )


        st.markdown("---")

        # ✅ 2. GENERATE FILES
        notes_to_pdf(st.session_state.final_notes)
        notes_to_ppt(st.session_state.final_notes)

        # ✅ 3. SHOW BUTTONS AFTER NOTES
        col1, col2, col3 = st.columns(3)

        with col1:
            with open("notes.pdf", "rb") as f:
                st.download_button(
                    "📄 Download PDF",
                    f,
                    file_name="notes.pdf",
                    mime="application/pdf"
                )

        with col2:
            with open("notes.pptx", "rb") as f:
                st.download_button(
                    "📊 Download PPT",
                    f,
                    file_name="notes.pptx",
                    mime="application/vnd.openxmlformats-officedocument.presentationml.presentation"
                )

        with col3:
            if st.button("🧠 Give Quiz"):
                st.session_state.quiz = generate_quiz(
                    st.session_state.final_notes,
                    api_key
                )
                st.session_state.page = "quiz"
                st.rerun()


# =========================
# QUIZ PAGE
# =========================
if st.session_state.page == "quiz":
    st.title("🧠 Quiz Time")

    quiz = st.session_state.quiz
    score = 0
    st.markdown(
        """
        <div style="
            background:#1f3a52;
            padding:16px;
            border-radius:14px;
            color:white;
            font-weight:600;
            margin-bottom:20px;
        ">
            Answer all questions and click Submit 🚀
        </div>
        """,
        unsafe_allow_html=True
    )


    # ✅ DISPLAY QUESTIONS
    if quiz and "questions" in quiz:
        for i, q in enumerate(quiz["questions"]):
            st.markdown('<div class="quiz-card">', unsafe_allow_html=True)

            st.subheader(f"Q{i+1}. {q['question']}")

            st.session_state.answers[i] = st.radio(
                "Choose one:",
                options=list(q["options"].keys()),
                format_func=lambda x: f"{x}. {q['options'][x]}",
                key=f"q{i}"
            )

            st.markdown('</div>', unsafe_allow_html=True)


    # ✅ SUBMIT QUIZ (ONLY ONCE)
    if st.button("✅ Submit Quiz"):
        for i, q in enumerate(quiz["questions"]):
            if st.session_state.answers.get(i) == q["answer"]:
                score += 1

        st.success(f"🎯 Your Score: {score} / 5")

    # 🔙 BACK TO HOME
    if st.button("🏠 Back to Home"):
        st.session_state.page = "notes"
        st.session_state.quiz = None
        st.session_state.answers = {}
        st.rerun()
