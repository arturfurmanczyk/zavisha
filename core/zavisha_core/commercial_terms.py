"""Topics of commercial terms, with their names and questions in both languages.

A request for proposal asks about them and an offer answers them. A question states no condition and no number: a
condition comes only from the user or a source.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


@dataclass(frozen=True)
class Topic:
    key: str
    name_en: str
    name_pl: str
    question_en: str
    question_pl: str
    in_request: bool = True  # False: only an offer has it


class TopicText(NamedTuple):
    key: str
    name: str
    question: str


TOPICS: tuple[Topic, ...] = (
    Topic("payment", "Payment", "Płatności",
          "When do you issue invoices, and how long is the time for payment?",
          "Kiedy wystawiacie faktury i jaki jest termin płatności?"),
    Topic("dates", "Dates", "Terminy",
          "When can you start, when is each part ready, and what do these dates depend on?",
          "Kiedy możecie zacząć, kiedy gotowa będzie każda część i od czego zależą te terminy?"),
    Topic("warranty", "Warranty", "Gwarancja",
          "How long is the warranty, what does it cover and what does it not cover?",
          "Jak długo trwa gwarancja, co obejmuje, a czego nie obejmuje?"),
    Topic("maintenance", "Maintenance and response times", "Utrzymanie i czasy reakcji",
          "What does maintenance after the start cover, and how fast do you respond to a failure and remove it?",
          "Co obejmuje utrzymanie po uruchomieniu i jak szybko reagujecie na awarię i ją usuwacie?"),
    Topic("acceptance", "Acceptance", "Odbiór",
          "How is the work accepted, who does it, and what happens when defects are found?",
          "Jak przebiega odbiór prac, kto go dokonuje i co się dzieje, gdy zostaną znalezione wady?"),
    Topic("code-rights", "Rights to the code", "Prawa do kodu",
          "Which rights to the code and to the other results pass to the client, when, and what stays under a licence?",
          "Jakie prawa do kodu i innych wyników pracy przechodzą na zamawiającego, kiedy, a co pozostaje na licencji?"),
    Topic("subcontractors", "Subcontractors", "Podwykonawcy",
          "Do subcontractors take part, in which work, and who answers for them?",
          "Czy w pracach biorą udział podwykonawcy, w których i kto za nich odpowiada?"),
    Topic("personal-data", "Personal data", "Dane osobowe",
          "Do you process personal data in this work, where, and on what terms?",
          "Czy w ramach prac przetwarzacie dane osobowe, gdzie i na jakich zasadach?"),
    Topic("ai", "Use of AI in the work", "Użycie AI w pracach",
          "Do you use AI tools in the work, for what, which data do they receive, and who checks the results?",
          "Czy używacie w pracach narzędzi AI, do czego, jakie dane do nich trafiają i kto sprawdza wyniki?"),
    Topic("change-rate", "Hourly rate for changes outside the scope", "Stawka godzinowa za zmiany poza zakresem",
          "What is the hourly rate for changes outside the scope, and how are such changes agreed?",
          "Jaka jest stawka godzinowa za zmiany poza zakresem i jak uzgadnia się takie zmiany?"),
    Topic("confidentiality", "Confidentiality", "Poufność",
          "Which information is confidential, for how long, and who may see it?",
          "Które informacje są poufne, jak długo i kto może je zobaczyć?", in_request=False),
    Topic("liability", "Liability", "Odpowiedzialność",
          "What does each side answer for, and is there a limit?",
          "Za co odpowiada każda ze stron i czy jest ustalony limit?", in_request=False),
)


def topics(lang: str, request: bool = True) -> tuple[TopicText, ...]:
    """The topics in one language (English unless `pl`): those a request asks about, or with `request=False` all."""
    polish = lang == "pl"
    return tuple(TopicText(t.key, t.name_pl if polish else t.name_en, t.question_pl if polish else t.question_en)
                 for t in TOPICS if t.in_request or not request)
