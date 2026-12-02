/* Разбор снимка экрана: маленький JSON-парсер без malloc и без внешних библиотек,
 * чтобы логику можно было проверять обычным gcc на компьютере (firmware/host). */
#include "proto.h"

#include <string.h>

#define MAX_DEPTH 12

typedef struct {
    const char *p, *end;
} cur_t;

static void ws(cur_t *c) {
    while (c->p < c->end && (*c->p == ' ' || *c->p == '\t' || *c->p == '\r' || *c->p == '\n')) c->p++;
}

static bool eat(cur_t *c, char ch) {
    ws(c);
    if (c->p < c->end && *c->p == ch) {
        c->p++;
        return true;
    }
    return false;
}

static bool lit(cur_t *c, const char *word) {
    ws(c);
    size_t n = strlen(word);
    if ((size_t) (c->end - c->p) >= n && memcmp(c->p, word, n) == 0) {
        c->p += n;
        return true;
    }
    return false;
}

static int hexv(char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

static bool hex4(cur_t *c, uint32_t *out) {
    if (c->end - c->p < 4) return false;
    uint32_t v = 0;
    for (int i = 0; i < 4; i++) {
        int h = hexv(c->p[i]);
        if (h < 0) return false;
        v = v * 16 + (uint32_t) h;
    }
    c->p += 4;
    *out = v;
    return true;
}

static size_t utf8_put(char *d, uint32_t cp) {
    if (cp == 0) cp = ' ';
    if (cp < 0x80) {
        d[0] = (char) cp;
        return 1;
    }
    if (cp < 0x800) {
        d[0] = (char) (0xC0 | (cp >> 6));
        d[1] = (char) (0x80 | (cp & 0x3F));
        return 2;
    }
    if (cp < 0x10000) {
        d[0] = (char) (0xE0 | (cp >> 12));
        d[1] = (char) (0x80 | ((cp >> 6) & 0x3F));
        d[2] = (char) (0x80 | (cp & 0x3F));
        return 3;
    }
    d[0] = (char) (0xF0 | (cp >> 18));
    d[1] = (char) (0x80 | ((cp >> 12) & 0x3F));
    d[2] = (char) (0x80 | ((cp >> 6) & 0x3F));
    d[3] = (char) (0x80 | (cp & 0x3F));
    return 4;
}

/* Строка JSON -> dst (cap байт с нулём). dst может быть NULL: строка пропускается.
 * Не помещающееся обрезается по границе символа UTF-8; переводы строк и табы -> пробел. */
static bool str(cur_t *c, char *dst, size_t cap) {
    ws(c);
    if (c->p >= c->end || *c->p != '"') return false;
    c->p++;
    size_t n = 0;
    bool room = dst != NULL && cap > 0;
    while (c->p < c->end) {
        unsigned char ch = (unsigned char) *c->p++;
        char tmp[4] = {0, 0, 0, 0};
        size_t k = 0;
        if (ch == '"') {
            if (dst != NULL && cap > 0) dst[n] = 0;
            return true;
        }
        if (ch == '\\') {
            if (c->p >= c->end) return false;
            char e = *c->p++;
            switch (e) {
            case '"': case '\\': case '/':
                tmp[0] = e;
                k = 1;
                break;
            case 'n': case 'r': case 't': case 'b': case 'f':
                tmp[0] = ' ';
                k = 1;
                break;
            case 'u': {
                uint32_t cp;
                if (!hex4(c, &cp)) return false;
                if (cp >= 0xD800 && cp < 0xDC00) {
                    uint32_t lo;
                    const char *save = c->p;
                    if (c->end - c->p >= 6 && c->p[0] == '\\' && c->p[1] == 'u') {
                        c->p += 2;
                        if (hex4(c, &lo) && lo >= 0xDC00 && lo < 0xE000) {
                            cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                        } else {
                            c->p = save;
                            cp = '?';
                        }
                    } else {
                        cp = '?';
                    }
                } else if (cp >= 0xDC00 && cp < 0xE000) {
                    cp = '?';
                }
                k = utf8_put(tmp, cp);
                break;
            }
            default:
                return false;
            }
        } else if (ch < 0x20) {
            tmp[0] = ' ';
            k = 1;
        } else if (ch < 0x80) {
            tmp[0] = (char) ch;
            k = 1;
        } else {
            size_t need = (ch >= 0xC2 && ch < 0xE0) ? 2 : (ch >= 0xE0 && ch < 0xF0) ? 3 : (ch >= 0xF0 && ch <= 0xF4) ? 4 : 0;
            bool ok = need > 0 && (size_t) (c->end - c->p) >= need - 1;
            for (size_t i = 1; ok && i < need; i++) ok = ((unsigned char) c->p[i - 1] & 0xC0) == 0x80;
            if (ok) {
                tmp[0] = (char) ch;
                for (size_t i = 1; i < need; i++) tmp[i] = c->p[i - 1];
                c->p += need - 1;
                k = need;
            } else {
                tmp[0] = '?';
                k = 1;
            }
        }
        if (room && n + k < cap) {
            memcpy(dst + n, tmp, k);
            n += k;
        } else {
            room = false;   /* дальше ничего не дописываем, чтобы не вставить короткий символ после обрезанного */
        }
    }
    return false;           /* строка не закрыта */
}

static bool num(cur_t *c, long *out) {
    ws(c);
    const char *start = c->p;
    bool neg = false;
    if (c->p < c->end && *c->p == '-') {
        neg = true;
        c->p++;
    }
    if (c->p >= c->end || *c->p < '0' || *c->p > '9') {
        c->p = start;
        return false;
    }
    long v = 0;
    while (c->p < c->end && *c->p >= '0' && *c->p <= '9') {
        if (v < 100000000L) v = v * 10 + (*c->p - '0');     /* насыщение около 1e9 */
        c->p++;
    }
    if (c->p < c->end && *c->p == '.') {
        c->p++;
        while (c->p < c->end && *c->p >= '0' && *c->p <= '9') c->p++;
    }
    if (c->p < c->end && (*c->p == 'e' || *c->p == 'E')) {
        c->p++;
        if (c->p < c->end && (*c->p == '+' || *c->p == '-')) c->p++;
        while (c->p < c->end && *c->p >= '0' && *c->p <= '9') c->p++;
    }
    *out = neg ? -v : v;
    return true;
}

static bool skip(cur_t *c, int depth) {
    if (depth > MAX_DEPTH) return false;
    ws(c);
    if (c->p >= c->end) return false;
    char ch = *c->p;
    if (ch == '"') return str(c, NULL, 0);
    if (ch == '{') {
        c->p++;
        if (eat(c, '}')) return true;
        for (;;) {
            if (!str(c, NULL, 0) || !eat(c, ':') || !skip(c, depth + 1)) return false;
            if (eat(c, ',')) continue;
            return eat(c, '}');
        }
    }
    if (ch == '[') {
        c->p++;
        if (eat(c, ']')) return true;
        for (;;) {
            if (!skip(c, depth + 1)) return false;
            if (eat(c, ',')) continue;
            return eat(c, ']');
        }
    }
    long v;
    return num(c, &v) || lit(c, "true") || lit(c, "false") || lit(c, "null");
}

static bool parse_ctx(cur_t *c, hd_snapshot_t *s, int depth) {
    if (lit(c, "null")) {
        s->has_ctx = false;
        return true;
    }
    if (!eat(c, '{')) return false;
    uint32_t used = 0, max = 0;
    long pct = 0;
    if (!eat(c, '}')) {
        for (;;) {
            char key[8];
            if (!str(c, key, sizeof key) || !eat(c, ':')) return false;
            long v;
            if (!strcmp(key, "used") || !strcmp(key, "max") || !strcmp(key, "pct")) {
                if (!num(c, &v)) return false;
                if (v < 0) v = 0;
                if (key[0] == 'u') used = (uint32_t) v;
                else if (key[0] == 'm') max = (uint32_t) v;
                else pct = v;
            } else if (!skip(c, depth + 1)) {
                return false;
            }
            if (eat(c, ',')) continue;
            if (!eat(c, '}')) return false;
            break;
        }
    }
    s->has_ctx = true;
    s->ctx_used = used;
    s->ctx_max = max;
    s->ctx_pct = (uint8_t) (pct > 100 ? 100 : pct);
    return true;
}

static bool parse_item(cur_t *c, hd_feed_t *it, int depth) {
    if (!eat(c, '{')) return false;
    memset(it, 0, sizeof *it);
    it->s = 'o';
    if (eat(c, '}')) return true;
    for (;;) {
        char key[8];
        if (!str(c, key, sizeof key) || !eat(c, ':')) return false;
        if (!strcmp(key, "s")) {
            char v[8];
            if (!str(c, v, sizeof v)) return false;
            it->s = !strcmp(v, "err") ? 'e' : !strcmp(v, "run") ? 'r' : 'o';
        } else if (!strcmp(key, "tool")) {
            if (!str(c, it->tool, sizeof it->tool)) return false;
        } else if (!strcmp(key, "text")) {
            if (!str(c, it->text, sizeof it->text)) return false;
        } else if (!skip(c, depth + 1)) {
            return false;
        }
        if (eat(c, ',')) continue;
        return eat(c, '}');
    }
}

static bool parse_feed(cur_t *c, hd_snapshot_t *s, int depth) {
    if (!eat(c, '[')) return false;
    s->feed_n = 0;
    if (eat(c, ']')) return true;
    for (;;) {
        hd_feed_t it;
        if (!parse_item(c, &it, depth + 1)) return false;
        if (s->feed_n < HD_FEED_MAX) {
            s->feed[s->feed_n++] = it;
        } else {                                  /* лента длиннее пяти: остаются последние пять */
            memmove(&s->feed[0], &s->feed[1], sizeof(hd_feed_t) * (HD_FEED_MAX - 1));
            s->feed[HD_FEED_MAX - 1] = it;
        }
        if (eat(c, ',')) continue;
        return eat(c, ']');
    }
}

static bool parse_state(const char *v, hd_state_t *out) {
    static const char *const names[] = {"idle", "listening", "working", "speaking", "stopped", "error"};
    for (size_t i = 0; i < sizeof names / sizeof names[0]; i++) {
        if (!strcmp(v, names[i])) {
            *out = (hd_state_t) i;
            return true;
        }
    }
    return false;
}

static bool parse_row(cur_t *c, hd_sess_t *r, int depth) {
    if (!eat(c, '{')) return false;
    memset(r, 0, sizeof *r);
    r->s = ST_IDLE;
    if (eat(c, '}')) return true;
    for (;;) {
        char key[8];
        long v;
        if (!str(c, key, sizeof key) || !eat(c, ':')) return false;
        if (!strcmp(key, "t")) {
            if (!str(c, r->t, sizeof r->t)) return false;
        } else if (!strcmp(key, "a")) {
            if (!str(c, r->a, sizeof r->a)) return false;
        } else if (!strcmp(key, "s")) {
            char name[12];
            if (!str(c, name, sizeof name)) return false;
            if (!parse_state(name, &r->s)) r->s = ST_IDLE;      /* незнакомое состояние строки - не повод терять снимок */
        } else if (!strcmp(key, "n")) {
            if (!num(c, &v)) return false;
            r->n = (uint16_t) (v < 0 ? 0 : v > 65535 ? 65535 : v);
        } else if (!strcmp(key, "sel")) {
            if (lit(c, "true")) r->sel = true;
            else if (lit(c, "false")) r->sel = false;
            else return false;
        } else if (!skip(c, depth + 1)) {
            return false;
        }
        if (eat(c, ',')) continue;
        return eat(c, '}');
    }
}

static bool parse_sess(cur_t *c, hd_snapshot_t *s, int depth) {
    if (!eat(c, '[')) return false;
    s->sess_n = 0;
    if (eat(c, ']')) return true;
    for (;;) {
        hd_sess_t r;
        if (!parse_row(c, &r, depth + 1)) return false;
        if (s->sess_n < HD_SESS_MAX) s->sess[s->sess_n++] = r;      /* лишние строки отбрасываются */
        if (eat(c, ',')) continue;
        return eat(c, ']');
    }
}

static bool parse_choice(cur_t *c, hd_choice_t *ch, int depth) {
    if (!eat(c, '{')) return false;
    memset(ch, 0, sizeof *ch);
    if (eat(c, '}')) return true;
    for (;;) {
        char key[8];
        if (!str(c, key, sizeof key) || !eat(c, ':')) return false;
        if (!strcmp(key, "k")) {
            if (!str(c, ch->k, sizeof ch->k)) return false;
        } else if (!strcmp(key, "t")) {
            if (!str(c, ch->t, sizeof ch->t)) return false;
        } else if (!skip(c, depth + 1)) {
            return false;
        }
        if (eat(c, ',')) continue;
        return eat(c, '}');
    }
}

static bool parse_choices(cur_t *c, hd_ask_t *a, int depth) {
    if (!eat(c, '[')) return false;
    a->choice_n = 0;
    if (eat(c, ']')) return true;
    for (;;) {
        hd_choice_t ch;
        if (!parse_choice(c, &ch, depth + 1)) return false;
        /* кнопка без ключа ответить не может; лишние кнопки отбрасываются */
        if (ch.k[0] != 0 && a->choice_n < HD_CHOICES_MAX) a->choice[a->choice_n++] = ch;
        if (eat(c, ',')) continue;
        return eat(c, ']');
    }
}

static bool parse_ask(cur_t *c, hd_ask_t *a, int depth) {
    memset(a, 0, sizeof *a);
    if (lit(c, "null")) return true;
    if (!eat(c, '{')) return false;
    if (!eat(c, '}')) {
        for (;;) {
            char key[8];
            if (!str(c, key, sizeof key) || !eat(c, ':')) return false;
            if (!strcmp(key, "id")) {
                if (!str(c, a->id, sizeof a->id)) return false;
            } else if (!strcmp(key, "kind")) {
                char kind[12];
                if (!str(c, kind, sizeof kind)) return false;
                a->kind = !strcmp(kind, "clarify") ? ASK_CLARIFY : ASK_APPROVAL;
            } else if (!strcmp(key, "text")) {
                if (!str(c, a->text, sizeof a->text)) return false;
            } else if (!strcmp(key, "detail")) {
                if (!str(c, a->detail, sizeof a->detail)) return false;
            } else if (!strcmp(key, "choices")) {
                if (!parse_choices(c, a, depth + 1)) return false;
            } else if (!skip(c, depth + 1)) {
                return false;
            }
            if (eat(c, ',')) continue;
            if (!eat(c, '}')) return false;
            break;
        }
    }
    a->has = a->id[0] != 0;      /* без id ответить нельзя: такой карточки нет */
    return true;
}

static size_t put_json_str(char *dst, size_t cap, size_t n, const char *s) {
    if (n == 0 || n >= cap) return 0;
    for (; *s; s++) {
        unsigned char ch = (unsigned char) *s;
        char esc[7];
        size_t k;
        if (ch == '"' || ch == '\\') {
            esc[0] = '\\';
            esc[1] = (char) ch;
            k = 2;
        } else if (ch < 0x20) {
            static const char hex[] = "0123456789abcdef";
            memcpy(esc, "\\u00", 4);
            esc[4] = hex[ch >> 4];
            esc[5] = hex[ch & 15];
            k = 6;
        } else {
            esc[0] = (char) ch;
            k = 1;
        }
        if (n + k >= cap) return 0;
        memcpy(dst + n, esc, k);
        n += k;
    }
    return n;
}

static size_t put_raw(char *dst, size_t cap, size_t n, const char *s) {
    size_t k = strlen(s);
    if (n + k >= cap) return 0;
    memcpy(dst + n, s, k);
    return n + k;
}

size_t hd_format_choose(char *buf, size_t cap, const char *id, const char *choice) {
    if (buf == NULL || cap == 0 || id == NULL || choice == NULL) return 0;
    size_t n = put_raw(buf, cap, 0, "{\"v\":1,\"ev\":\"choose\",\"id\":\"");
    n = put_json_str(buf, cap, n, id);
    if (n) n = put_raw(buf, cap, n, "\",\"choice\":\"");
    if (n) n = put_json_str(buf, cap, n, choice);
    if (n) n = put_raw(buf, cap, n, "\"}\n");
    if (n == 0) {
        buf[0] = 0;
        return 0;
    }
    buf[n] = 0;
    return n;
}

bool hd_parse(const char *line, size_t len, hd_snapshot_t *out) {
    if (line == NULL || out == NULL) return false;
    hd_snapshot_t s;
    memset(&s, 0, sizeof s);
    cur_t c = {line, line + len};
    bool got_v = false, got_state = false;
    if (!eat(&c, '{')) return false;
    if (!eat(&c, '}')) {
        for (;;) {
            char key[16];
            long v;
            if (!str(&c, key, sizeof key) || !eat(&c, ':')) return false;
            if (!strcmp(key, "v")) {
                if (!num(&c, &v) || v != 1) return false;
                got_v = true;
            } else if (!strcmp(key, "state")) {
                char name[12];
                if (!str(&c, name, sizeof name) || !parse_state(name, &s.state)) return false;
                got_state = true;
            } else if (!strcmp(key, "ctx")) {
                if (!parse_ctx(&c, &s, 1)) return false;
            } else if (!strcmp(key, "task")) {
                if (!str(&c, s.task, sizeof s.task)) return false;
            } else if (!strcmp(key, "text")) {
                if (!str(&c, s.text, sizeof s.text)) return false;
            } else if (!strcmp(key, "last")) {
                if (!str(&c, s.last, sizeof s.last)) return false;
            } else if (!strcmp(key, "step")) {
                if (!num(&c, &v)) return false;
                s.step = (uint16_t) (v < 0 ? 0 : v > 65535 ? 65535 : v);
            } else if (!strcmp(key, "elapsed")) {
                if (!num(&c, &v)) return false;
                s.elapsed = (uint32_t) (v < 0 ? 0 : v);
            } else if (!strcmp(key, "feed")) {
                if (!parse_feed(&c, &s, 1)) return false;
            } else if (!strcmp(key, "theme")) {
                char name[8];
                if (!str(&c, name, sizeof name)) return false;
                s.theme = !strcmp(name, "list") ? TH_LIST : TH_ORB;
            } else if (!strcmp(key, "lang")) {
                char name[8];
                if (!str(&c, name, sizeof name)) return false;
                s.lang = !strcmp(name, "en") ? LANG_EN : LANG_RU;
            } else if (!strcmp(key, "title")) {
                if (!str(&c, s.title, sizeof s.title)) return false;
            } else if (!strcmp(key, "sess")) {
                if (!parse_sess(&c, &s, 1)) return false;
            } else if (!strcmp(key, "ask")) {
                if (!parse_ask(&c, &s.ask, 1)) return false;
            } else if (!skip(&c, 1)) {
                return false;
            }
            if (eat(&c, ',')) continue;
            if (!eat(&c, '}')) return false;
            break;
        }
    }
    ws(&c);
    if (c.p != c.end || !got_v || !got_state) return false;
    *out = s;
    return true;
}

const char *hd_linebuf_push(hd_linebuf_t *lb, uint8_t byte, size_t *len) {
    if (byte == '\n') {
        bool ok = !lb->overflow;
        size_t n = lb->n;
        lb->n = 0;
        lb->overflow = false;
        if (!ok) return NULL;
        while (n > 0 && lb->buf[n - 1] == '\r') n--;
        if (n == 0) return NULL;
        lb->buf[n] = 0;
        *len = n;
        return lb->buf;
    }
    if (lb->overflow) return NULL;
    if (lb->n >= sizeof lb->buf - 1) {      /* строка без конца: выбросить и дождаться '\n' */
        lb->overflow = true;
        lb->n = 0;
        return NULL;
    }
    lb->buf[lb->n++] = (char) byte;
    return NULL;
}
