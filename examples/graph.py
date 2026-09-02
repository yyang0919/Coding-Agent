from collections import deque
import sys


def num_islands(grid):
    """Return the number of islands in a 2D grid using BFS.

    Land cells may be represented by 1 or '1'. Water cells may be
    represented by 0 or '0'. Islands are connected horizontally or
    vertically; diagonal cells are not connected.
    """
    if not grid or not grid[0]:
        return 0

    rows, cols = len(grid), len(grid[0])
    visited = [[False] * cols for _ in range(rows)]
    directions = ((1, 0), (-1, 0), (0, 1), (0, -1))

    def is_land(r, c):
        return grid[r][c] == 1 or grid[r][c] == "1"

    islands = 0

    for r in range(rows):
        for c in range(cols):
            if visited[r][c] or not is_land(r, c):
                continue

            islands += 1
            queue = deque([(r, c)])
            visited[r][c] = True

            while queue:
                cur_r, cur_c = queue.popleft()
                for dr, dc in directions:
                    nr, nc = cur_r + dr, cur_c + dc
                    if (
                        0 <= nr < rows
                        and 0 <= nc < cols
                        and not visited[nr][nc]
                        and is_land(nr, nc)
                    ):
                        visited[nr][nc] = True
                        queue.append((nr, nc))

    return islands


def _parse_grid_from_stdin():
    """Read a 0/1 grid from stdin.

    Supported input formats:
    - continuous rows, for example: 11000
    - space-separated rows, for example: 1 1 0 0 0

    Empty input or input without any 0/1 cells is treated as an empty grid.
    """
    lines = [line.strip() for line in sys.stdin if line.strip()]
    if not lines:
        return []

    grid = []
    for line in lines:
        if " " in line:
            row = [cell for cell in line.split() if cell in {"0", "1"}]
        else:
            row = [cell for cell in line if cell in {"0", "1"}]

        if row:
            grid.append(row)

    return grid


def main():
    grid = _parse_grid_from_stdin()
    print(num_islands(grid))


if __name__ == "__main__":
    main()
