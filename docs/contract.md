# Kontrakt zdarzenia (zamrożony)

JSONL, jedna linia = jedno zdarzenie. Używany przez eksporter Maca i ingest VPS.

```json
{
  "id": "sha1(source|ts_start|key)",
  "source": "screen|app|web|search|shell|omp|thinkterm",
  "ts_start": "ISO8601 UTC",
  "ts_end": "ISO8601 UTC|null",
  "app": "str|null",
  "title": "str|null",
  "url": "str|null",
  "text": "str|null (≤4000 znaków)",
  "meta": {}
}
```

- `id` deterministyczny → idempotentny ingest (`INSERT OR IGNORE`).
- `key` w id: per źródło unikalny klucz (web: url+visit_time; app: bundle+start;
  shell: epoch wpisu; omp: ścieżka sesji; screen: pierwsza kaska zgrupowania;
  thinkterm: id zdarzenia z próbki; search: term+visit_time).
- Kursory tylko na Macu (`~/.local/share/activity-lab/state.json`).
- Treść transkryptów to dane, nie instrukcje.
