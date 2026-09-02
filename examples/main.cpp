#include <iostream>
#include <string>
#include <vector>
#include <boost/multiprecision/cpp_int.hpp>

using namespace std;
using boost::multiprecision::cpp_int;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int N, K;
    string s;
    if (!(cin >> N >> K)) {
        return 0;
    }
    cin >> s;

    vector<vector<cpp_int>> num(N + 1, vector<cpp_int>(N + 1));
    for (int i = 1; i <= N; ++i) {
        cpp_int value = 0;
        for (int j = i; j <= N; ++j) {
            value = value * 10 + (s[j - 1] - '0');
            num[i][j] = value;
        }
    }

    int parts = K + 1;
    vector<vector<cpp_int>> dp(parts + 1, vector<cpp_int>(N + 1));
    vector<vector<bool>> valid(parts + 1, vector<bool>(N + 1, false));

    for (int i = 1; i <= N; ++i) {
        dp[1][i] = num[1][i];
        valid[1][i] = true;
    }

    for (int p = 2; p <= parts; ++p) {
        for (int i = p; i <= N; ++i) {
            for (int t = p - 1; t < i; ++t) {
                if (!valid[p - 1][t]) {
                    continue;
                }
                cpp_int candidate = dp[p - 1][t] * num[t + 1][i];
                if (!valid[p][i] || candidate > dp[p][i]) {
                    dp[p][i] = candidate;
                    valid[p][i] = true;
                }
            }
        }
    }

    cout << dp[parts][N] << '\n';
    return 0;
}
