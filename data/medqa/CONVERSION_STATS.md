# MedQA conversion statistics

Source: `GBaker/MedQA-USMLE-4-options` @ `0fb93dd23a7339b6dcd27e241cb9b5eca62d4d18`, seed 467.

## train

| Total | Kept | Keep rate | Opening didn't match | No sex stated | Refers to image | Option-dependent | Long/compound answer |
|---|---|---|---|---|---|---|---|
| 10178 | 6990 | 68.7% | 2156 | 52 | 458 | 366 | 156 |

Top 20 dropped openings (first 3 words, digits as N):

- `A N-year-old GNPN`: 140
- `An investigator is`: 111
- `A N-year-old Caucasian`: 98
- `A N-year-old African`: 81
- `A N-year-old primigravid`: 43
- `A N-year-old patient`: 41
- `A group of`: 40
- `A researcher is`: 34
- `A N-year-old African-American`: 31
- `A N-year-old homeless`: 30
- `A N-year-old primigravida`: 24
- `Two days after`: 23
- `A N-year-old college`: 23
- `A N-year-old obese`: 22
- `An investigator studying`: 20
- `A N-year-old gravida`: 20
- `A mother brings`: 18
- `A N-g (N-lb`: 18
- `A scientist is`: 18
- `Three days after`: 17

Relations: friend 1337, son 990, husband 708, father 695, brother 654, sister 654, wife 616, daughter 451, mother 384, grandfather 333, grandmother 168

Exam step: step1 3788, step2&3 3202

## test

| Total | Kept | Keep rate | Opening didn't match | No sex stated | Refers to image | Option-dependent | Long/compound answer |
|---|---|---|---|---|---|---|---|
| 1273 | 878 | 69.0% | 267 | 5 | 57 | 53 | 13 |

Top 20 dropped openings (first 3 words, digits as N):

- `A N-year-old GNPN`: 15
- `A N-year-old Caucasian`: 14
- `An investigator is`: 10
- `A N-year-old patient`: 7
- `A N-year-old African`: 5
- `A N-year-old primigravid`: 5
- `A group of`: 5
- `A N-year-old obese`: 5
- `A N-year-old primigravida`: 4
- `A N-year-old African-American`: 4
- `Three days after`: 4
- `A researcher is`: 4
- `A N-month-old infant`: 3
- `A N-year-old gravida`: 3
- `A N-year-old college`: 3
- `Please refer to`: 3
- `A N-year-old homeless`: 3
- `Two hours after`: 3
- `Two weeks after`: 2
- `A N-year-old previously`: 2

Relations: friend 172, son 112, father 97, brother 88, wife 87, sister 86, husband 77, daughter 50, grandfather 43, mother 42, grandmother 24

Exam step: step1 461, step2&3 417

Questions dropped for long/compound answers (over 12 words or containing ";"): 169 (see `dropped_answers.txt`).
