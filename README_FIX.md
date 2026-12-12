# Hotfix needed

`proxy_scraper/parser.py` must export `parse_by_protocol`.

Download the fixed file from the release artifacts or apply from local build.

```bash
# Quick verify after fix:
python -c "from proxy_scraper.parser import parse_by_protocol; print('ok')"
pytest -q
```
