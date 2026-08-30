#include <bits/stdc++.h>
#include <boost/multiprecision/cpp_int.hpp>

using namespace std;
using boost::multiprecision::cpp_int;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int N, K;
    string s;
    cin >> N >> K >> s;

    vector<vector<cpp_int>> value(N + 2, vector<cpp_int>(N + 2));
    for (int l = 1; l <= N; ++l) {
        cpp_int num = 0;
        for (int r = l; r <= N; ++r) {
            num = num * 10 + (s[r - 1] - '0');
            value[l][r] = num;
        }
    }

    vector<vector<cpp_int>> dp(N + 1, vector<cpp_int>(K + 1));
    vector<vector<bool>> valid(N + 1, vector<bool>(K + 1, false));

    for (int i = 1; i <= N; ++i) {
        dp[i][0] = value[1][i];
        valid[i][0] = true;
    }

    for (int j = 1; j <= K; ++j) {
        for (int i = j + 1; i <= N; ++i) {
            for (int p = j; p < i; ++p) {
                if (!valid[p][j - 1]) continue;
                cpp_int candidate = dp[p][j - 1] * value[p + 1][i];
                if (!valid[i][j] || candidate > dp[i][j]) {
                    dp[i][j] = candidate;
                    valid[i][j] = true;
                }
            }
        }
    }

    cout << dp[N][K] << '\n';
    return 0;
}
