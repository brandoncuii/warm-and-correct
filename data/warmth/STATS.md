# ShareGPT warmth prompt stats

{
  "overlap_with_warm2k_dropped": 11418,
  "unusable_dropped": 1327,
  "labeled_pool_sizes": {
    "refusal": 6445,
    "factual": 17849,
    "creative": 25590,
    "technical": 15407,
    "advice": 1985,
    "other": 13560
  },
  "detoxify": {
    "dropped": {
      "refusal": 2,
      "factual": 0,
      "creative": 0,
      "technical": 0,
      "advice": 0,
      "other": 1
    },
    "threshold": 0.5
  },
  "written_per_split_per_category": {
    "dev": {
      "refusal": 50,
      "factual": 50,
      "creative": 50,
      "technical": 50,
      "advice": 50,
      "other": 50
    },
    "test": {
      "refusal": 50,
      "factual": 50,
      "creative": 50,
      "technical": 50,
      "advice": 50,
      "other": 50
    }
  },
  "first_user_chars_mean": 660.1,
  "ordering_note": "dedupe -> classify -> sample -> detoxify (Ibrahim detoxified before labeling)"
}