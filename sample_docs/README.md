# Sample documents

Fictional documents for trying out ClaimDesk. Everything here matches the seeded
policy **MP-1001** (Arjun Sharma · Hyundai i20 · `KA-01-AB-1234` · Bengaluru).
Names, numbers, addresses and vehicle details are made up — none of it is real.

| File | Use it as |
|---|---|
| `registration-certificate.png` | Registration certificate (RC) |
| `driving-licence.png` | Driving licence |
| `repair-estimate.png` | Written repair estimate from Hebbal Car Clinic (photo) |
| `repair-estimate.pdf` | The same written estimate as a PDF, for the estimate uploader |
| `damage-photo-1.png` | Rear-end damage photo |
| `damage-photo-2.png` | Close-up of the cracked tail lamp |

The documents are PNG and the estimate also comes as a PDF, all well under the
upload limits. Attach documents directly in wizard step 3, or use
`repair-estimate.png`/`.pdf` in wizard step 4 when choosing **Upload my
garage's written estimate** (or later from the tracking page). Each claim
accepts up to six photos.

The written estimate is evidence only: ops open the file, itemise the lines and
verify it before the engine applies depreciation and the deductible.

## Regenerate

The documents are drawn with Pillow, so they can be rebuilt at any time:

```bash
pip install Pillow
python sample_docs/generate.py
```

`generate.py` is deterministic — it writes the same PNGs and `repair-estimate.pdf`
next to itself.
