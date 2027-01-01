"""Fixed replies that are spoken in the language of the turn.

The harness names the reason with a code, and its own messages are English.
"""

from collections.abc import Mapping
from typing import Literal

from hic_svnt_nexus.harness.events import FailureCode

type FixedReply = FailureCode | Literal["unsupported"]

FIXED_REPLIES: Mapping[str, Mapping[FixedReply, str]] = {
    "en": {
        "routing_failed": "I could not decide how to handle that. Try again in a moment.",
        "skill_failed": "Something went wrong while handling your request.",
        "timeout": "Your request took too long.",
        "internal_error": "Something went wrong inside Nexus.",
        "model_busy": "The language model is busy. Try again in a moment.",
        "model_unavailable": "The language model is not available.",
        "model_failed": "The language model did not give a usable answer.",
        "answer_truncated": "The answer became too long and was cut off. Please ask for less.",
        "unsupported": "Sorry, I can't help with that yet.",
    },
    "it": {
        "routing_failed": "Non ho capito come gestire la richiesta. Riprova tra un momento.",
        "skill_failed": "Qualcosa è andato storto con la tua richiesta.",
        "timeout": "La tua richiesta ha richiesto troppo tempo.",
        "internal_error": "Qualcosa è andato storto in Nexus.",
        "model_busy": "Il modello linguistico è occupato. Riprova tra un momento.",
        "model_unavailable": "Il modello linguistico non è disponibile.",
        "model_failed": "Il modello linguistico non ha dato una risposta utilizzabile.",
        "answer_truncated": "La risposta era troppo lunga ed è stata interrotta. Chiedi di meno.",
        "unsupported": "Mi dispiace, non posso ancora aiutarti con questo.",
    },
    "es": {
        "routing_failed": "No supe cómo tratar la petición. Inténtalo de nuevo en un momento.",
        "skill_failed": "Algo salió mal con tu petición.",
        "timeout": "Tu petición tardó demasiado.",
        "internal_error": "Algo salió mal en Nexus.",
        "model_busy": "El modelo de lenguaje está ocupado. Inténtalo de nuevo en un momento.",
        "model_unavailable": "El modelo de lenguaje no está disponible.",
        "model_failed": "El modelo de lenguaje no dio una respuesta válida.",
        "answer_truncated": "La respuesta era demasiado larga y se cortó. Pide algo más breve.",
        "unsupported": "Lo siento, todavía no puedo ayudarte con eso.",
    },
}
"""Has an entry for every language that can be configured."""

NOTICES: Mapping[str, str] = {
    "en": "Let me check.",
    "it": "Un attimo, controllo.",
    "es": "Un momento, lo miro.",
}
"""Said as soon as a tool is used, because the answer then takes some seconds."""

TOO_LONG: Mapping[str, str] = {
    "en": "That answer is too long to say aloud. Please ask for a shorter one.",
    "it": "Questa risposta è troppo lunga da leggere. Chiedine una più breve.",
    "es": "Esta respuesta es demasiado larga para leerla. Pide una más breve.",
}
"""Said instead of an answer that is complete, but too long to listen to."""

PREVIEWS: Mapping[str, str] = {
    "en": "Good morning. This is my voice, and this is how loud I am.",
    "it": "Buongiorno. Questa è la mia voce, e questo è il mio volume.",
    "es": "Buenos días. Esta es mi voz, y este es mi volumen.",
}
"""What a voice says when somebody tries it on the Settings page."""
