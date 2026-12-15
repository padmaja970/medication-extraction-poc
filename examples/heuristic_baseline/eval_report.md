| Case | Gold | Pred | TP | FP | FN | Precision | Recall | Record exact | End-to-end exact | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| case_01_typed_clean | 9 | 9 | 9 | 0 | 0 | 1.00 | 1.00 | 77.8% | 77.8% | 0.0000 |
| case_02_scanned_mixed | 7 | 4 | 4 | 0 | 3 | 1.00 | 0.57 | 0.0% | 0.0% | 0.0000 |
| case_03_messy_typed | 8 | 8 | 8 | 0 | 0 | 1.00 | 1.00 | 12.5% | 12.5% | 0.0000 |
| **All** | 24 | 21 | 21 | 0 | 3 | 1.00 | 0.88 | 38.1% | 33.3% | 0.0000 |

Field accuracy on matched records:

| Field | Correct | Total | Accuracy |
|---|---:|---:|---:|
| dose | 19 | 21 | 90.5% |
| frequency | 17 | 21 | 81.0% |
| start_date | 16 | 21 | 76.2% |
| prescriber | 13 | 21 | 61.9% |
| page | 13 | 21 | 61.9% |
| status | 18 | 21 | 85.7% |

Citation grounding: 21 verified, 0 quote not found, 0 unverifiable (scanned page), 0 page out of range.

Distractor hits (allergy/family-history/denied/supplement entities output as medications): 0
