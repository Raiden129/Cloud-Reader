package main

import (
	"crypto/sha1"
	"encoding/base64"
	"encoding/json"
	"io"
	"log"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"

	"github.com/h2non/bimg"
)

/* ────────────── constants ────────────── */

const (
	cacheRoot          = "/var/cache/img"
	maxW, maxH         = 6000, 12000 
	chunkHeight        = 8192        
	fallbackResizeStep = 0.85        
)

var targetKB = map[string]float64{
	"avif": 50,
	"webp": 75,
	"jpeg": 110,
}

var httpClient = http.Client{Timeout: 12 * time.Second}

/* ────────────── types ─────────────────── */

type MetaResponse struct {
	Width  int `json:"width"`
	Height int `json:"height"`
	Chunks int `json:"chunks"`
}

/* ────────────── helpers ───────────────── */

func shaSum(b []byte) string {
	sum := sha1.Sum(b)
	return base64.RawURLEncoding.EncodeToString(sum[:])
}

func fetchOriginal(url string) ([]byte, error) {
	req, err := http.NewRequest("GET", url, nil)
	if err != nil {
		return nil, err
	}
	switch {
	case strings.Contains(url, "bato.to"):
		req.Header.Set("Referer", "https://bato.to/")
	case strings.Contains(url, "meo.comick"):
		req.Header.Set("Referer", "https://comick.io/")
	}

	res, err := httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	if res.StatusCode >= 400 {
		return nil, &http.ProtocolError{ErrorString: "origin error " + res.Status}
	}
	return io.ReadAll(res.Body)
}

func decodeURL(k string) string {
	if dec, err := base64.RawURLEncoding.DecodeString(k); err == nil &&
		strings.HasPrefix(string(dec), "http") {
		return string(dec)
	}
	
	if !strings.HasPrefix(k, "http") {
		if !strings.Contains(k, ".") {
			k += ".jpg"
		}
		return "https://meo.comick.pictures/" + k
	}
	return k
}

/* ────────────── /meta ─────────────────── */

func metaHandler(w http.ResponseWriter, r *http.Request) {
	uKey := r.URL.Query().Get("u")
	if uKey == "" {
		http.Error(w, "u?", http.StatusBadRequest)
		return
	}

	buf, err := fetchOriginal(decodeURL(uKey))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}

	size, err := bimg.NewImage(buf).Size()
	if err != nil {
		http.Error(w, "bimg.Size failed", http.StatusInternalServerError)
		return
	}

	chunks := 1
	if size.Height > chunkHeight {
		chunks = (size.Height + chunkHeight - 1) / chunkHeight
	}

	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(MetaResponse{
		Width:  size.Width,
		Height: size.Height,
		Chunks: chunks,
	})
}

/* ────────────── /image ────────────────── */

func imageHandler(w http.ResponseWriter, r *http.Request) {
	qs := r.URL.Query()
	uKey := qs.Get("u")
	if uKey == "" {
		http.Error(w, "u?", http.StatusBadRequest)
		return
	}

	wantW, _ := strconv.Atoi(qs.Get("w"))
	fmt := qs.Get("fmt")
	if fmt == "" {
		fmt = "avif"
	}
	chunkNum, _ := strconv.Atoi(qs.Get("chunk"))

	cacheKey := shaSum([]byte(uKey + qs.Get("w") + fmt + qs.Get("chunk"))) + "." + fmt
	cachePath := filepath.Join(cacheRoot, cacheKey)

	if data, err := os.ReadFile(cachePath); err == nil {
		w.Header().Set("Content-Type", "image/"+fmt)
		w.Header().Set("Cache-Control", "max-age=2592000,immutable")
		_, _ = w.Write(data)
		return
	}

	/* ---------- download source ---------- */
	buf, err := fetchOriginal(decodeURL(uKey))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}

	/* ---------- optional chunk extract ---- */
	if chunkNum > 0 {
		full := bimg.NewImage(buf)
		sz, _ := full.Size()
		top := (chunkNum - 1) * chunkHeight
		h := chunkHeight
		if top+h > sz.Height {
			h = sz.Height - top
		}
		if buf, err = full.Extract(top, 0, sz.Width, h); err != nil {
			http.Error(w, "bimg.Extract failed", http.StatusInternalServerError)
			return
		}
	}

	/* ---------- clean-ups & guards -------- */
	img := bimg.NewImage(buf)
	meta, _ := img.Metadata()
	if meta.Alpha {
		buf, _ = img.Colourspace(bimg.InterpretationSRGB)
		img = bimg.NewImage(buf)
	}
	buf, _ = img.AutoRotate()

	sz, _ := bimg.NewImage(buf).Size()

	if wantW > 0 && sz.Width > wantW {
		buf, _ = bimg.NewImage(buf).Resize(wantW, 0)
		sz, _ = bimg.NewImage(buf).Size()
	}

	if sz.Width > maxW || sz.Height > maxH {
		rw := float64(maxW) / float64(sz.Width)
		rh := float64(maxH) / float64(sz.Height)
		ratio := math.Min(rw, rh)
		if ratio < 1 {
			newW := int(float64(sz.Width) * ratio)
			newH := int(float64(sz.Height) * ratio)
			buf, _ = bimg.NewImage(buf).Resize(newW, newH)
			sz = bimg.ImageSize{Width: newW, Height: newH}
		}
	}

	/* ---------- encode -------------------- */
	imgType, lossless := pickType(fmt, meta.Type)
	targetPerMP := targetKB[fmt]

	quality := 75
	if fmt == "avif" {
		quality = 60
	}

	var out []byte
	for attempt := 0; attempt < 4; attempt++ {
		opts := bimg.Options{Type: imgType, Quality: quality, Speed: 6, Lossless: lossless}
		out, err = bimg.NewImage(buf).Process(opts)

		if err == nil {
			finalSz, _ := bimg.NewImage(out).Size()
			mpx := float64(finalSz.Width*finalSz.Height) / 1_000_000
			if mpx == 0 || float64(len(out))/1024 <= targetPerMP*mpx || quality <= 30 {
				break
			}
		}

		if err != nil && strings.Contains(err.Error(), "image too large") && fmt == "avif" {
			ratio := float64(chunkHeight) / float64(sz.Height)
			if ratio > fallbackResizeStep {
				ratio = fallbackResizeStep
			}
			newW := int(float64(sz.Width) * ratio)
			newH := int(float64(sz.Height) * ratio)
			buf, _ = bimg.NewImage(buf).Resize(newW, newH)
			sz = bimg.ImageSize{Width: newW, Height: newH}
			continue
		}

		if err != nil && fmt != "webp" {
			log.Printf("%s failed for %s – fallback to WebP", strings.ToUpper(fmt), decodeURL(uKey))
			fmt, imgType, lossless = "webp", bimg.WEBP, false
			targetPerMP = targetKB["webp"]
			quality = 80
			continue
		}

		quality -= 8
	}

	/* ---------- cache & serve ------------- */
	_ = os.WriteFile(cachePath, out, 0644)
	w.Header().Set("Content-Type", "image/"+fmt)
	w.Header().Set("Cache-Control", "max-age=2592000,immutable")
	_, _ = w.Write(out)
}



func pickType(fmt, src string) (bimg.ImageType, bool) {
	switch fmt {
	case "webp":
		if src == "png" || src == "gif" {
			return bimg.WEBP, true
		}
		return bimg.WEBP, false
	case "jpeg":
		return bimg.JPEG, false
	default:
		return bimg.AVIF, false
	}
}



func main() {
	log.Printf("imgsvc v2.2 starting… GOMAXPROCS=%d", runtime.GOMAXPROCS(0))
	if err := os.MkdirAll(cacheRoot, 0o755); err != nil {
		log.Fatal(err)
	}
	http.HandleFunc("/", imageHandler) 
	http.HandleFunc("/meta", metaHandler)
	log.Fatal(http.ListenAndServe("127.0.0.1:9000", nil))
}