function numericTuple(value: string): number[] {
  return value
    .split("+")
    .map((part) => Number(part))
    .filter((part) => Number.isFinite(part));
}

export function compareStorylineIds(left: string, right: string): number {
  const leftParts = numericTuple(left);
  const rightParts = numericTuple(right);
  const length = Math.max(leftParts.length, rightParts.length);
  for (let index = 0; index < length; index += 1) {
    const leftPart = leftParts[index];
    const rightPart = rightParts[index];
    if (leftPart === undefined) {
      return -1;
    }
    if (rightPart === undefined) {
      return 1;
    }
    if (leftPart !== rightPart) {
      return leftPart - rightPart;
    }
  }
  return left.localeCompare(right, "zh-CN", {
    numeric: true,
    sensitivity: "base",
  });
}
