// Playback order belongs to the lecture's home collection.

export function followingLecture(courses, courseId, lectureId) {
  const course = courses.find((candidate) => candidate.id === courseId);
  const index = course?.lectures.indexOf(lectureId) ?? -1;
  if (index < 0) return { course: null, index: -1, next: null };
  return { course, index, next: course.lectures[index + 1] || null };
}

export function precedingLecture(courses, courseId, lectureId) {
  const { course, index } = followingLecture(courses, courseId, lectureId);
  return { course, index, previous: index > 0 ? course.lectures[index - 1] : null };
}
