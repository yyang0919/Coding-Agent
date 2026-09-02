from collections import deque
from typing import List


class Solution:
    """Solve the classic Number of Islands problem using BFS."""

    def numIslands(self, grid: List[List[str]]) -> int:
        """
        Count islands in a 2D grid.

        An island is formed by horizontally or vertically connected land cells
        represented by '1'. Water cells are represented by '0'.
        """
        if not grid or not grid[0]:
            return 0

        rows, cols = len(grid), len(grid[0])
        visited = [[False] * cols for _ in range(rows)]
        islands = 0
        directions = ((1, 0), (-1, 0), (0, 1), (0, -1))

        for row in range(rows):
            for col in range(cols):
                if grid[row][col] == "1" and not visited[row][col]:
                    islands += 1
                    queue = deque([(row, col)])
                    visited[row][col] = True

                    while queue:
                        current_row, current_col = queue.popleft()

                        for delta_row, delta_col in directions:
                            next_row = current_row + delta_row
                            next_col = current_col + delta_col

                            if (
                                0 <= next_row < rows
                                and 0 <= next_col < cols
                                and grid[next_row][next_col] == "1"
                                and not visited[next_row][next_col]
                            ):
                                visited[next_row][next_col] = True
                                queue.append((next_row, next_col))

        return islands


def num_islands(grid: List[List[str]]) -> int:
    """Convenience function for counting islands with BFS."""
    return Solution().numIslands(grid)


if __name__ == "__main__":
    example_grid_1 = [
        ["1", "1", "1", "1", "0"],
        ["1", "1", "0", "1", "0"],
        ["1", "1", "0", "0", "0"],
        ["0", "0", "0", "0", "0"],
    ]

    example_grid_2 = [
        ["1", "1", "0", "0", "0"],
        ["1", "1", "0", "0", "0"],
        ["0", "0", "1", "0", "0"],
        ["0", "0", "0", "1", "1"],
    ]

    # Basic checks for the BFS implementation and common edge cases.
    assert num_islands([]) == 0
    assert num_islands([[]]) == 0
    assert num_islands([["0", "0"], ["0", "0"]]) == 0
    assert num_islands([["1", "1"], ["1", "1"]]) == 1
    assert num_islands(example_grid_1) == 1
    assert num_islands(example_grid_2) == 3

    print(num_islands(example_grid_1))
    print(num_islands(example_grid_2))
