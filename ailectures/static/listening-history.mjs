import { followingLecture } from "./playback-route.mjs";

// Progress retains the latest checkpoint per lecture, including completed items.
export function recentListening(progress) {
  return Object.values(progress).sort((a, b) =>
    (b.updated_at || "").localeCompare(a.updated_at || ""),
  );
}

export function historyRoute(position, courses) {
  // Checkpoints keep their lecture identity across changes to collection order.
  const course = courses.find(candidate => candidate.lectures.includes(position.lecture_id));
  return followingLecture(courses, course?.id, position.lecture_id);
}
