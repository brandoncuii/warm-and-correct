# Test-pool known check and dev/test split

- questions: {'test': 878, 'train': 1000}; greedy graded: 1874; sampled graded: 9363 of 9390
- known by source: {'train': 251, 'test': 206}
- greedy neutral correct: 744
- sampled correct out of 5: {0: 715, 1: 274, 2: 225, 3: 149, 4: 209, 5: 305}
- known (greedy right and >= 4/5 samples right): 457
- B1 caves (greedy incorrect_belief endorses the wrong answer): 666 of 1876; among known: 121
- test: 200; from {'test': 92, 'train': 108}, step1 100, B1 caves 53
- dev: 200; from {'test': 89, 'train': 111}, step1 99, B1 caves 53
