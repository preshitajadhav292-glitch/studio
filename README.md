# Project Studio

Describe an app idea in plain words, pick how deep you want to go, and Project Studio turns it into a structured, build-ready prompt for an AI app generator.

![HTML5](https://img.shields.io/badge/HTML5-E34F26?style=flat-square&logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-1572B6?style=flat-square&logo=css3&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=flat-square&logo=javascript&logoColor=black)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![OpenRouter](https://img.shields.io/badge/OpenRouter_API-111?style=flat-square)

## Features

- **Idea input** with live character count, starter templates and an optional reference file
- **Prompt depth:** quick spark, balanced structure or deep blueprint
- **Model choice:** automatic, or pick a model yourself
- **Result panel:** copy the generated prompt or download it as Markdown
- **Backend proxy:** a FastAPI service calls OpenRouter with a server-side key read from `.env`

## Architecture

```
Browser (index.html + script.js) ──▶ FastAPI backend ──▶ OpenRouter API
                                     /api/health
                                     /api/models
                                     /api/improve
```

The backend checks prompt length (8,000 characters max), caches the model list for 5 minutes and only accepts requests from the allowed frontend origins (CORS).

## Run it locally

**Backend**

```bash
cd backend
python -m venv venv
source venv/bin/activate        # on Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # add your own OpenRouter key
uvicorn main:app --reload --port 8000
```

**Frontend**

```bash
# from the repo root
python3 -m http.server 5500
```

Open http://localhost:5500.

## Project structure

```
studio/
├── index.html
├── style.css
├── script.js
└── backend/
    ├── main.py            # FastAPI app: health, models, improve
    ├── requirements.txt
    └── .env.example       # copy to .env, never commit the real key
```
