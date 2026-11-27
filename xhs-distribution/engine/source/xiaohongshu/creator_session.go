package xiaohongshu

import (
	"github.com/go-rod/rod"
	"github.com/pkg/errors"
	"time"
)

const urlOfCreatorHome = `https://creator.xiaohongshu.com/?source=official`
const creatorSessionTimeout = 20 * time.Second

// CheckCreatorSession validates the rendered creator home; legacy cookie names
// are neither required nor sufficient evidence of an authenticated session.
func CheckCreatorSession(page *rod.Page) error { return ensureCreatorSession(page) }

func ensureCreatorSession(page *rod.Page) error {
	if hasCreatorSession(page) {
		return nil
	}
	if err := page.Navigate(urlOfCreatorHome); err != nil {
		return errors.Wrap(err, "PRE_SUBMIT_FAILED: 打开创作者中心失败")
	}
	deadline := time.Now().Add(creatorSessionTimeout)
	for time.Now().Before(deadline) {
		if hasCreatorSession(page) {
			return nil
		}
		time.Sleep(500 * time.Millisecond)
	}
	return errors.New("PRE_SUBMIT_FAILED: 创作者中心尚未就绪，未上传、未点击发布")
}

func hasCreatorSession(page *rod.Page) bool {
	result, err := page.Eval(`() => {
  const text=document.body?.innerText||'';
  return location.hostname==='creator.xiaohongshu.com' &&
   !location.pathname.includes('login') &&
   text.includes('发布笔记') && text.includes('笔记管理');
 }`)
	return err == nil && result.Value.Bool()
}
