# Sample documents

Fictional documents for trying out ClaimDesk. Everything here matches the seeded
policy **MP-1001** (Arjun Sharma · Hyundai i20 · `KA-01-AB-1234` · Bengaluru).
Names, numbers, addresses and vehicle details are made up — none of it is real.

| File | Use it as |
|---|---|
| `registration-certificate.png` | Registration certificate (RC) |
| `driving-licence.png` | Driving licence |
| `repair-estimate.png` | Repair estimate from Hebbal Car Clinic |
| `damage-photo-1.png` | Rear-end damage photo |
| `damage-photo-2.png` | Close-up of the cracked tail lamp |

All files are PNG, well under the 5 MB upload limit, and can be attached
directly in wizard step 3 or from the tracking page. Each claim accepts up to
six photos.

## Regenerate

The images are drawn with Pillow, so they can be rebuilt at any time:

```bash
pip install Pillow
python sample_docs/generate.py
```

`generate.py` is deterministic — it writes the same five PNGs next to itself.
