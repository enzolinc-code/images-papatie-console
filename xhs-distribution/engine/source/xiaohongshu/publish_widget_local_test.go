package xiaohongshu

import (
	"fmt"
	"github.com/go-rod/rod"
	"github.com/go-rod/rod/lib/launcher"
	"os"
	"testing"
)

// 仅操作空白本地模拟页面，不登录、不联网发布。
func TestPublishWidgetClosedShadowLocal(t *testing.T) {
	binary := os.Getenv("XHS_TEST_BROWSER")
	if binary == "" {
		t.Skip("设置 XHS_TEST_BROWSER 后测试本地 closed Shadow DOM")
	}
	l := launcher.New().Bin(binary).Headless(true).UserDataDir(t.TempDir())
	u, err := l.Launch()
	if err != nil {
		t.Fatal(err)
	}
	b := rod.New().ControlURL(u)
	if err = b.Connect(); err != nil {
		t.Fatal(err)
	}
	defer l.Cleanup()
	defer b.Close()
	for _, width := range []int{600, 864, 1200} {
		t.Run(fmt.Sprint(width), func(t *testing.T) {
			page := b.MustPage()
			defer page.Close()
			page.MustSetDocumentContent(fmt.Sprintf(`<xhs-publish-btn is-publish="true" submit-disabled="false"></xhs-publish-btn><script>
   window.sent=0;window.saved=0;
   const w=document.querySelector('xhs-publish-btn');w.style.display='block';w.style.width='%dpx';
   const r=w.attachShadow({mode:'closed'});r.innerHTML='<style>div{display:flex;justify-content:center;gap:24px;height:90px;align-items:center}button{width:120px;height:40px}</style><div><button class="save">暂存离开</button><button class="bg-red">发布</button></div>';
   r.querySelector('.save').onclick=()=>window.saved++;
   r.querySelector('.bg-red').onclick=()=>window.sent++;
   </script>`, width))
			if err := clickPublishWidget(page, page.MustElement("xhs-publish-btn")); err != nil {
				t.Fatal(err)
			}
			if page.MustEval(`()=>window.sent`).Int() != 1 || page.MustEval(`()=>window.saved`).Int() != 0 {
				t.Fatal("未精确命中真实发布按钮")
			}
		})
	}
	t.Run("disabled", func(t *testing.T) {
		page := b.MustPage()
		defer page.Close()
		page.MustSetDocumentContent(`<xhs-publish-btn></xhs-publish-btn><script>window.sent=0;const r=document.querySelector('xhs-publish-btn').attachShadow({mode:'closed'});r.innerHTML='<button class="bg-red" disabled>发布</button>';r.querySelector('button').onclick=()=>window.sent++;</script>`)
		if err := clickPublishWidget(page, page.MustElement("xhs-publish-btn")); err == nil {
			t.Fatal("禁用按钮必须停止")
		}
		if page.MustEval(`()=>window.sent`).Int() != 0 {
			t.Fatal("不得点击禁用按钮")
		}
	})
}
