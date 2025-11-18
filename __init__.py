"""
AI Vocab Card Generator - Anki Add-on
Automatically generates vocabulary card fields using AI/LLM APIs
"""

from aqt import mw, gui_hooks
from aqt.qt import *
from aqt.utils import showInfo, showWarning, tooltip
from anki.hooks import addHook
import json
import urllib.request
import urllib.error

# Default configuration
DEFAULT_CONFIG = {
    "api_endpoint": "",
    "api_key": "",
    "model": "gpt-4o-mini",
    "use_chatopenai": False,
    "prompt_template": """Please create a vocabulary card for the following subtitle line.
Return ONLY a JSON object with these exact keys:

Subtitle: {{subtitle}}
Context Before: {{contextBefore}}
Context After: {{contextAfter}}
Source: {{source}}

Return JSON format:
{
  "expression": "the main word or phrase to learn",
  "reading": "pronunciation/reading (e.g., hiragana for Japanese)",
  "meaning": "definition in English or target language",
  "notes": "grammar notes, usage tips, etc."
}""",
    "field_mapping": {
        "expression": "Expression",
        "reading": "Reading",
        "meaning": "Meaning",
        "notes": "Notes"
    },
    "context_sentences": 1
}


def get_config():
    """Load configuration from Anki's config system"""
    config = mw.addonManager.getConfig(__name__)
    if not config:
        config = DEFAULT_CONFIG.copy()
        mw.addonManager.writeConfig(__name__, config)
    return config


def save_config(config):
    """Save configuration to Anki's config system"""
    mw.addonManager.writeConfig(__name__, config)


# Optional dependency for OpenAI-compatible client
try:
    from langchain_openai import ChatOpenAI
except ImportError:
    ChatOpenAI = None


class ConfigDialog(QDialog):
    """Configuration dialog for the add-on"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = get_config()
        self.setup_ui()

    def setup_ui(self):
        self.setWindowTitle("AI Vocab Card Generator - Settings")
        self.setMinimumWidth(600)
        self.setMinimumHeight(500)

        layout = QVBoxLayout()

        # API Settings
        api_group = QGroupBox("API Settings")
        api_layout = QFormLayout()

        self.endpoint_input = QLineEdit(self.config.get("api_endpoint", ""))
        api_layout.addRow("API Endpoint:", self.endpoint_input)

        self.api_key_input = QLineEdit(self.config.get("api_key", ""))
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        api_layout.addRow("API Key:", self.api_key_input)

        self.use_chatopenai_checkbox = QCheckBox(
            "Use ChatOpenAI client (OpenAI-compatible, requires langchain-openai)"
        )
        self.use_chatopenai_checkbox.setChecked(
            self.config.get("use_chatopenai", False)
        )
        api_layout.addRow("ChatOpenAI:", self.use_chatopenai_checkbox)

        self.model_input = QLineEdit(self.config.get("model", "gpt-4o-mini"))
        api_layout.addRow("Model:", self.model_input)

        api_group.setLayout(api_layout)
        layout.addWidget(api_group)

        # Prompt Template
        prompt_group = QGroupBox("Prompt Template")
        prompt_layout = QVBoxLayout()

        prompt_info = QLabel(
            "Available placeholders: {{subtitle}}, {{contextBefore}}, {{contextAfter}}, {{source}}"
        )
        prompt_info.setWordWrap(True)
        prompt_layout.addWidget(prompt_info)

        self.prompt_input = QTextEdit()
        self.prompt_input.setPlainText(self.config.get("prompt_template", ""))
        self.prompt_input.setMinimumHeight(150)
        prompt_layout.addWidget(self.prompt_input)

        prompt_group.setLayout(prompt_layout)
        layout.addWidget(prompt_group)

        # Field Mapping
        mapping_group = QGroupBox("Field Mapping (AI JSON key → Anki field name)")
        mapping_layout = QVBoxLayout()

        self.mapping_table = QTableWidget()
        self.mapping_table.setColumnCount(2)
        self.mapping_table.setHorizontalHeaderLabels(
            ["AI JSON Key", "Anki Field Name"]
        )
        self.mapping_table.horizontalHeader().setStretchLastSection(True)

        field_mapping = self.config.get("field_mapping", {})
        self.mapping_table.setRowCount(len(field_mapping))

        for i, (json_key, field_name) in enumerate(field_mapping.items()):
            self.mapping_table.setItem(i, 0, QTableWidgetItem(json_key))
            self.mapping_table.setItem(i, 1, QTableWidgetItem(field_name))

        mapping_layout.addWidget(self.mapping_table)

        # Buttons for adding/removing mapping rows
        mapping_btn_layout = QHBoxLayout()
        add_mapping_btn = QPushButton("Add Row")
        add_mapping_btn.clicked.connect(self.add_mapping_row)
        remove_mapping_btn = QPushButton("Remove Row")
        remove_mapping_btn.clicked.connect(self.remove_mapping_row)
        mapping_btn_layout.addWidget(add_mapping_btn)
        mapping_btn_layout.addWidget(remove_mapping_btn)
        mapping_btn_layout.addStretch()
        mapping_layout.addLayout(mapping_btn_layout)

        mapping_group.setLayout(mapping_layout)
        layout.addWidget(mapping_group)

        # Context sentences setting
        context_layout = QHBoxLayout()
        context_layout.addWidget(QLabel("Context sentences to include:"))
        self.context_spin = QSpinBox()
        self.context_spin.setMinimum(0)
        self.context_spin.setMaximum(5)
        self.context_spin.setValue(self.config.get("context_sentences", 1))
        context_layout.addWidget(self.context_spin)
        context_layout.addStretch()
        layout.addLayout(context_layout)

        # Save/Cancel buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.save_settings)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setLayout(layout)

    def add_mapping_row(self):
        row = self.mapping_table.rowCount()
        self.mapping_table.insertRow(row)
        self.mapping_table.setItem(row, 0, QTableWidgetItem(""))
        self.mapping_table.setItem(row, 1, QTableWidgetItem(""))

    def remove_mapping_row(self):
        current_row = self.mapping_table.currentRow()
        if current_row >= 0:
            self.mapping_table.removeRow(current_row)

    def save_settings(self):
        # Collect field mapping
        field_mapping = {}
        for i in range(self.mapping_table.rowCount()):
            json_key_item = self.mapping_table.item(i, 0)
            field_name_item = self.mapping_table.item(i, 1)
            if json_key_item and field_name_item:
                json_key = json_key_item.text().strip()
                field_name = field_name_item.text().strip()
                if json_key and field_name:
                    field_mapping[json_key] = field_name

        # Save configuration
        self.config = {
            "api_endpoint": self.endpoint_input.text().strip(),
            "api_key": self.api_key_input.text().strip(),
            "model": self.model_input.text().strip(),
            "use_chatopenai": self.use_chatopenai_checkbox.isChecked(),
            "prompt_template": self.prompt_input.toPlainText(),
            "field_mapping": field_mapping,
            "context_sentences": self.context_spin.value(),
        }

        save_config(self.config)
        tooltip("Settings saved!")
        self.accept()


def show_config_dialog():
    """Show the configuration dialog"""
    dialog = ConfigDialog(mw)
    dialog.exec()


def call_ai_api(prompt_text, config):
    """Call the AI API with the given prompt.

    Supports:
    - OpenAI-compatible chat/completions endpoint
    - Gemini generateContent endpoint (Google AI Studio style)
    - ChatOpenAI client (langchain-openai) when enabled in config
    """
    api_endpoint = config.get("api_endpoint", "").strip()
    api_key = config.get("api_key", "").strip()
    use_chatopenai = config.get("use_chatopenai", False)

    if not api_endpoint and not use_chatopenai:
        raise Exception("API endpoint is not configured.")
    if not api_key:
        raise Exception("API key is not configured.")

    try:
        # ===== ChatOpenAI client path =====
        if use_chatopenai:
            if ChatOpenAI is None:
                raise Exception(
                    "ChatOpenAI is not available. Install the 'langchain-openai' package to use this option."
                )

            
            base_url = None
            if api_endpoint:
                base_url = api_endpoint.strip().rstrip("/")
                if base_url.endswith("/chat/completions"):
                    base_url = base_url.rsplit("/chat/completions", 1)[0]

            try:
                llm = ChatOpenAI(
                    model=config.get("model", "gpt-4o-mini"),
                    api_key=api_key or None,
                    base_url=base_url or None,
                    temperature=0.7,
                )
            except TypeError:
                # Backwards compatibility for older langchain-openai versions
                llm = ChatOpenAI(
                    model=config.get("model", "gpt-4o-mini"),
                    openai_api_key=api_key or None,  # type: ignore
                    base_url=base_url or None,
                    temperature=0.7,
                )

            result = llm.invoke(prompt_text)
            if hasattr(result, "content"):
                return result.content
            return str(result)

        # ===== GEMINI PATH =====
        if "generativelanguage.googleapis.com" in api_endpoint:
            # Build URL with ?key=API_KEY
            if "?" in api_endpoint:
                url = f"{api_endpoint}&key={api_key}"
            else:
                url = f"{api_endpoint}?key={api_key}"

            request_data = {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt_text}
                        ]
                    }
                ],
                "generationConfig": {
                    "temperature": 0.7
                },
            }

            headers = {
                "Content-Type": "application/json",
            }

            req = urllib.request.Request(
                url,
                data=json.dumps(request_data).encode("utf-8"),
                headers=headers,
                method="POST",
            )

            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))

            # Gemini response: candidates[0].content.parts[*].text
            candidates = result.get("candidates", [])
            if not candidates:
                return None

            content = candidates[0].get("content", {})
            parts = content.get("parts", [])
            texts = [
                p.get("text", "")
                for p in parts
                if isinstance(p, dict) and "text" in p
            ]
            return "\n".join(texts).strip() if texts else None

        # ===== OPENAI-COMPATIBLE PATH  =====
        request_data = {
            "model": config.get("model", "gpt-4o-mini"),
            "messages": [
                {"role": "user", "content": prompt_text}
            ],
            "temperature": 0.7,
        }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        req = urllib.request.Request(
            api_endpoint,
            data=json.dumps(request_data).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        with urllib.request.urlopen(req, timeout=120) as response:
            result = json.loads(response.read().decode("utf-8"))

        if "choices" in result and result["choices"]:
            content = result["choices"][0]["message"]["content"]
            return content

        return None

    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8") if e.fp else "No error details"
        raise Exception(f"HTTP Error {e.code}: {error_body}")
    except Exception as e:
        raise Exception(f"API call failed: {str(e)}")


def parse_ai_response(response_text):
    """
    Parse the AI response and extract JSON.

    Strategy:
    1. Try to parse the whole response as JSON.
    2. Try to extract JSON from ```json ... ``` blocks.
    3. Try to find any {...} JSON object in the text.
    4. Try to interpret the text as a Python dict (single quotes, etc.).
    5. FINAL FALLBACK: if nothing works, use the entire response as the
       'meaning' field so the add-on still fills something instead of failing.
    """
    import re
    import ast

    if not response_text:
        raise ValueError("Empty response from AI")

    text = response_text.strip()

    # If the whole response is wrapped in ```...```, strip that first
    if text.startswith("```") and text.endswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    # 1) Try direct JSON on the cleaned text
    try:
        return json.loads(text)
    except Exception:
        pass

    # 2) Try JSON inside markdown code blocks
    json_match = re.search(
        r'```(?:json)?\s*(\{.*?\})\s*```',
        text,
        re.DOTALL,
    )
    if json_match:
        candidate = json_match.group(1)
        try:
            return json.loads(candidate)
        except Exception:
            pass

    # 3) Try to find the first {...} object in the text
    json_match = re.search(
        r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}',
        text,
        re.DOTALL,
    )
    if json_match:
        candidate = json_match.group(0)
        try:
            return json.loads(candidate)
        except Exception:
            pass

    # 4)  ast.literal_eval
    try:
        obj = ast.literal_eval(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    # 5) FINAL FALLBACK: 
    #    avoid a hard failure.
    return {
        "expression": "",
        "reading": "",
        "meaning": text,
        "notes": "",
    }


def generate_with_ai(editor):
    """Generate vocab card fields using AI"""
    config = get_config()

    # Check if API key is configured
    if not config.get("api_key"):
        showWarning(
            "Please configure your API key in the settings first.\n\n"
            "Tools → Add-ons → AI Vocab Card Generator → Config"
        )
        return

    # Get current note
    note = editor.note
    if not note:
        showWarning("No note found")
        return

    # Get subtitle from a field
    subtitle = ""
    possible_subtitle_fields = ["Sentence", "Subtitle", "Text", "Expression"]

    for field_name in possible_subtitle_fields:
        if field_name in note:
            subtitle = note[field_name]
            if subtitle:
                break

    if not subtitle:
        showWarning(
            "No subtitle text found. Please fill in the Sentence/Subtitle field first."
        )
        return

    # Build the prompt with placeholders
    prompt_template = config.get("prompt_template", "")
    prompt = prompt_template.replace("{{subtitle}}", subtitle)
    prompt = prompt.replace("{{contextBefore}}", "")  # Can be enhanced later
    prompt = prompt.replace("{{contextAfter}}", "")
    prompt = prompt.replace("{{source}}", "")

    # Show loading indicator
    editor.web.eval("document.body.style.cursor = 'wait';")
    tooltip("Generating with AI...", period=2000)

    try:
        # Call AI API
        response_text = call_ai_api(prompt, config)

        if not response_text:
            raise Exception("Empty response from AI")

        # Parse response
        ai_data = parse_ai_response(response_text)

        # Map fields
        field_mapping = config.get("field_mapping", {})
        updated_fields = []

        for ai_key, anki_field in field_mapping.items():
            if ai_key in ai_data and anki_field in note:
                note[anki_field] = str(ai_data[ai_key])
                updated_fields.append(anki_field)

        # Update the editor
        editor.loadNote()

        if updated_fields:
            tooltip(f"✓ Generated fields: {', '.join(updated_fields)}")
        else:
            showWarning(
                "No fields were updated. Check your field mapping in settings."
            )

    except Exception as e:
        showWarning(f"Error generating card:\n\n{str(e)}")
    finally:
        # Reset cursor
        editor.web.eval("document.body.style.cursor = 'default';")


def add_editor_button(buttons, editor):
    """Add the 'Generate with AI' button to the editor"""
    button = editor.addButton(
        icon=None,
        cmd="ai_generate",
        func=lambda e=editor: generate_with_ai(e),
        tip="Generate vocab card with AI (Ctrl+Shift+G)",
        label="Generate with AI",
    )
    buttons.append(button)
    return buttons


# Add keyboard shortcut
def setup_shortcuts(shortcuts, editor):
    """Setup keyboard shortcuts"""
    shortcuts.append(("Ctrl+Shift+G", lambda: generate_with_ai(editor)))


# Initialize the add-on
def init_addon():
    """Initialize the add-on"""
    # Add menu item for configuration
    action = QAction("AI Vocab Card Generator Config", mw)
    action.triggered.connect(show_config_dialog)
    mw.form.menuTools.addAction(action)

    # Add editor button
    gui_hooks.editor_did_init_buttons.append(add_editor_button)

    # Add keyboard shortcuts
    gui_hooks.editor_did_init_shortcuts.append(setup_shortcuts)


# Run initialization
init_addon()
