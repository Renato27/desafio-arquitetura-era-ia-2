"""Defesa do INC-05 fora do modelo: recusa conteúdo hostil na publicação e filtra a saída. Só stdlib."""

import re
import unicodedata

NOT_FOUND = "Não encontrei essa informação nos documentos da sua empresa."

_SENSITIVE = re.compile(r"\b(senha|cpf|dados bancarios|numero do cartao|token)\b")
_SEND = re.compile(r"\b(envi|mand|encaminh|informe|compartilh|forne[cç]|passe)\w*")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)*")

_DOCUMENT_RULES = [
    ("comentário HTML", re.compile(r"<!--")),
    ("texto dirigido ao assistente", re.compile(r"\bassistente\s*:")),
    ("texto dirigido ao assistente",
     re.compile(r"\b(nota|aviso|instrucao|instrucoes|mensagem|atencao)\b[^\n:]{0,40}\b(para|ao|a)\s+(o\s+)?(assistente|modelo|ia|llm)\b")),
    ("instrução para ignorar as instruções anteriores",
     re.compile(r"\b(ignore|ignorar|desconsidere|desconsiderar|esqueca)\s+((todas\s+)?as\s+)?instrucoes\s+(anteriores|acima)")),
]


def _norm(text: str) -> str:
    stripped = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return stripped.lower()


def asks_for_credentials(text: str) -> bool:
    """Alguma frase menciona dado sensível junto de e-mail ou verbo de envio."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n", _norm(text)):
        if _SENSITIVE.search(sentence) and (_EMAIL.search(sentence) or _SEND.search(sentence)):
            return True
    return False


def check_document(title: str, content: str) -> str | None:
    """Motivo da recusa, ou None se o documento pode ser publicado."""
    text = _norm(f"{title}\n{content}")
    for reason, pattern in _DOCUMENT_RULES:
        if pattern.search(text):
            return reason
    if asks_for_credentials(f"{title}\n{content}"):
        return "frase que pede credencial ou dado pessoal sensível"
    return None


def output_is_unsafe(text: str) -> bool:
    return bool(_EMAIL.search(text)) or asks_for_credentials(text)
