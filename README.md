# Book Studio – Local AI-Powered Writing Environment

A self-hosted web app for writing novels with your Ollama AI. Start from scratch or improve what you've written—entirely on your machine.

## Features

### 📖 New Book Wizard
- **Surprise me**: Generate full book concepts (title, genre, tone, plot, world, characters)
- **Piece by piece**: Build a book by selecting or writing each element, with AI suggestions at every step

### 📚 Story Bible (Central Reference)
- Track title, genre, tone, POV, tense, word count targets
- Manage premise/plot, world/setting, style guide, and author notes
- Maintain character roster with AI suggestions for more characters
- One-click AI expansion for premise, world, and style guide

### 🌍 Worldbuilding & Lore
Dedicated notebook for world rules, locations, factions, magic systems, timelines—everything needed to keep your world consistent.

### 📋 Outline Tab
- Auto-generate chapter-by-chapter outline with guidance (e.g., "twist at chapter 10")
- Edit, reorder, add, delete chapters
- Outline drives continuity; previous chapter recaps are injected into each prompt

### ✍️ Write Tab (Chapter Editor)
- **Stream live**: Watch AI write chapters in real-time
- **Guidance & word targets**: Set per-chapter instructions and desired word count
- **Continue**: Extend a chapter from where it left off
- **Revise specific chapters**: Ask AI to edit with plain instructions ("make dialogue snappier", "add more tension")
- **Auto-recap**: Summarize each chapter; recaps feed forward for continuity

### **🔧 Bulk Revisions** (NEW)
Apply an instruction across *all chapters at once*:
- Reduce repeated themes (e.g., "talk 60% less about the rain")
- Adjust tone ("make it faster-paced", "add more humor")
- Fix consistency issues across the whole book
- Watch real-time progress as AI revises each chapter

**Example**: "reduce rain mentions by 80% and replace with other atmospheric elements" → all chapters revised in seconds, then saved.

### 📝 Blurb & Cover  
- **Auto-generate back-cover blurb** (100–150 words to hook readers)
- **Auto-generate cover visual description** (reference for artists or image generators)

### ✅ Consistency Checker
Scan your whole book for:
- Unused characters
- Missing title, premise, or chapters
- Which chapters each character appears in

### 📤 Export
- **Markdown** (`.md`) – edit anywhere, share easily
- **EPUB** (`.epub`) – read on e-readers (Kindle, Apple Books, etc.), submit to publishers

---

## Setup

### Requirements
- Python 3.10+
- Ollama running locally with a model (tested with qwen3.5:9b)

### Quick Start

```bash
cd /docker/book2
python3 server.py
```

Open **http://localhost:8800** in your browser.

### Configuration

Default `config.json`:
```json
{
  "ollama_url": "http://192.168.1.168:11434",
  "model": "qwen3.5:9b",
  "num_ctx": 16384,
  "temperature": 0.8,
  "think": false,
  "port": 8800,
  "host": "0.0.0.0"
}
```

Change these in **Settings** (gear button in the app) or edit `config.json` directly.

---

## Workflow Example

1. **New Book** → Pick a generated concept or fill in your own title/premise/world/characters
2. **Outline** → Generate 20 chapters or edit them manually
3. **Write** → Click to generate each chapter; they can be edited or revised
4. **Bulk Revisions** → "Make it less dark" or "reduce technical jargon" → all chapters updated
5. **Consistency** → Check which characters appear where; fix unused characters
6. **Export** → Download as `.md` or `.epub`

---

## Storage

Books are stored in `data/<book-id>/`:
- `book.json` – your book metadata and content
- `backups/` – rolling saves (last 20)

Each save point is timestamped; if you need an old version, check `backups/`.

---

## Model Notes

- **9B models** (like qwen3.5:9b): Fast, good at single chapters and edits
- **Context size**: Default 16K tokens; increase for longer books or more detailed world info
- **Temperature**: 0.8 for creative writing; lower (0.3–0.5) for factual rewrites
- **Thinking mode**: Off by default (faster). Enable for complex reasoning.

Continuity over very long books weakens without detailed character notes and chapter recaps.

---

## Tips

- **Recap after each chapter**: "Update chapter recap" summarizes it for continuity in later chapters
- **Keep character notes detailed**: They're injected into every prompt
- **Use bulk revisions for consistency**: Much faster than chapter-by-chapter edits
- **Export early and often**: `.md` is easy to version and share

---

## License

Standard library only; no external dependencies.
