package xiaohongshu

import "testing"

func TestPublishSuccessURL(t *testing.T) {
	cases := []struct {
		url  string
		want bool
	}{
		{"https://creator.xiaohongshu.com/publish/success?source=official", true},
		{"https://creator.xiaohongshu.com/publish/publish?source=official&published=true", true},
		{"https://creator.xiaohongshu.com/publish/publish?source=official", false},
		{"https://creator.xiaohongshu.com/publish/publish?published=false", false},
		{"https://creator.xiaohongshu.com/publish/publish?redirect=published%3Dtrue", false},
		{"https://creator.xiaohongshu.com/login", false},
		{"https://creator.xiaohongshu.com/", false},
		{"https://example.com/publish/success", false},
		{"https://creator.xiaohongshu.com.evil.test/publish/success", false},
		{"http://creator.xiaohongshu.com/publish/success", false},
		{"not a url", false},
	}
	for _, c := range cases {
		t.Run(c.url, func(t *testing.T) {
			if got := publishSuccessURL(c.url); got != c.want {
				t.Fatalf("got %v want %v", got, c.want)
			}
		})
	}
}
