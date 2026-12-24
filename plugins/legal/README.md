# legal

A Zavisha plugin for legal questions for a lawyer: flags become questions with quoted provisions from official sources, a brief in Word and the answer back into the project.

## Commands

- `/legal:review` - turns the consequence flags of an idea or change into legal questions in a case file, with quoted provisions from official sources.
- `/legal:brief` - writes a brief in Word from the case file and records it as sent.
- `/legal:answer` - records the lawyer's answer in the case file and shows what is still open.

## Needs

This plugin needs `zavisha` (the click guard and approval) and `analyst` (the import of an opinion and the requirements).

## No legal opinion

This plugin gives no legal opinion: an analyst flags a risk and a lawyer judges it. The plugin only carries the question, the quoted provisions and the answer between the project and the lawyer.
