package xiaohongshu

import "testing"

func TestVerificationRequiredText(t *testing.T) {
	tests := []struct {
		name string
		text string
		want bool
	}{
		{
			name: "identity scan modal",
			text: "扫码验证 为保护账号安全，请使用已登录该账号的小红书 APP 扫码验证身份",
			want: true,
		},
		{
			name: "plain QR login is not publish verification",
			text: "登录小红书 扫描二维码",
			want: false,
		},
		{
			name: "success text is not verification",
			text: "笔记已发布 查看笔记",
			want: false,
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			if got := verificationRequiredText(test.text); got != test.want {
				t.Fatalf("verificationRequiredText(%q) = %v, want %v", test.text, got, test.want)
			}
		})
	}
}
