import sys


def main() -> None:
    data = sys.stdin.read().split()
    if not data:
        return

    n = int(data[0])
    k = int(data[1])
    s = data[2]

    # value[i][j] is the integer represented by s[i:j].
    value = [[0] * (n + 1) for _ in range(n + 1)]
    for i in range(n):
        num = 0
        for j in range(i + 1, n + 1):
            num = num * 10 + (ord(s[j - 1]) - ord('0'))
            value[i][j] = num

    parts = k + 1
    dp = [[None] * (n + 1) for _ in range(parts + 1)]

    for i in range(1, n + 1):
        dp[1][i] = value[0][i]

    for p in range(2, parts + 1):
        for i in range(p, n + 1):
            best = None
            for t in range(p - 1, i):
                if dp[p - 1][t] is None:
                    continue
                candidate = dp[p - 1][t] * value[t][i]
                if best is None or candidate > best:
                    best = candidate
            dp[p][i] = best

    print(dp[parts][n])


if __name__ == "__main__":
    main()
