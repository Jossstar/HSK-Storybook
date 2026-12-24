#include "story_v2.h"
#include <string.h>
#ifdef ESP_PLATFORM
#include "esp_partition.h"
#include "esp_rom_crc.h"
#endif

#define SECTOR V2_ERASE_BLOCK
#define COMMIT 0xc0dec0deu
story_library_t library;
static const uint8_t *parts[2];
static const uint32_t sizes[] = {V2_PART_BOOKS_A_SIZE, V2_PART_BOOKS_B_SIZE};
static uint16_t u16(const uint8_t *p) { return p[0] | p[1] << 8; }
static uint32_t u32(const uint8_t *p) { return u16(p) | (uint32_t)u16(p+2) << 16; }
static uint32_t aligned(uint32_t n) { return (n + SECTOR-1) & ~(SECTOR-1); }
static uint32_t crc(uint32_t c, const uint8_t *p, unsigned len) {
#ifdef ESP_PLATFORM
    return esp_rom_crc32_le(c,p,len);
#else
    c = ~c;
    while (len--) {
        c ^= *p++;
        for (int i=0; i<8; ++i) c = (c>>1) ^ ((c&1) ? 0xedb88320u : 0);
    }
    return ~c;
#endif
}
static bool header(const uint8_t *p, const char *magic, unsigned len, unsigned at) {
    if (memcmp(p, magic, 4) || u16(p+4)!=1) return false;
    uint32_t c = crc(crc(0,p,at), (const uint8_t *)"\0\0\0",4);
    return crc(c,p+at+4,len-at-4)==u32(p+at);
}
static bool valid_text(const uint8_t *p, unsigned n) {
    unsigned fields=0;
    if (!n || p[n-1]) return false;
    while (n) {
        unsigned b=*p++; --n;
        if (!b) ++fields;
        if (b<128) continue;
        if (b<0xc2 || b>0xf4) return false;
        unsigned k=b<0xe0 ? 1 : b<0xf0 ? 2 : 3;
        if (n<k || (b==0xe0 && *p<0xa0) || (b==0xed && *p>=0xa0) ||
            (b==0xf0 && *p<0x90) || (b==0xf4 && *p>=0x90)) return false;
        n-=k;
        while (k--) if ((*p++ & 0xc0)!=0x80) return false;
    }
    return fields==5;
}
static bool gallery_valid(const uint8_t *g) {
    if (!g || !header(g,"RGA2",60,32) || u32(g+36)!=COMMIT || u32(g+56)) return false;
    unsigned n=u16(g+6), start=u32(g+24), size=u32(g+28), pixels=0;
    if (!n || n>4096 || u32(g+12)!=SECTOR || u32(g+16)!=24*n || start%SECTOR ||
        start<SECTOR+24*n || start>V2_ROLE_ART_TOTAL || size>V2_ROLE_ART_TOTAL-start ||
        crc(0,g+SECTOR,24*n)!=u32(g+20)) return false;
    for (const uint8_t *e=g+SECTOR; e<g+SECTOR+24*n; e+=24) {
        unsigned w=u16(e+2), h=u16(e+4), fmt=u16(e+6), off=u32(e+8), len=u32(e+12);
        if (u16(e)==65535 || !((w==56 && h==32) || (w==192 && h==112)) || fmt>1 ||
            len!=w*h*2+fmt*w*h/8 || off%2 || off>size || len>size-off || u32(e+20) ||
            crc(0,g+start+off,len)!=u32(e+16)) return false;
        for (const uint8_t *q=g+SECTOR; q<e; q+=24)
            if (u16(e)==u16(q) || (off<u32(q+8)+u32(q+12) && u32(q+8)<off+len)) return false;
        pixels+=w*h*2;
        if (pixels>V2_ROLE_ART_STATIC) return false;
    }
    return aligned(start+size)-pixels<=V2_ROLE_ART_TOTAL-V2_ROLE_ART_STATIC;
}
static const uint8_t *image(const uint8_t *g, unsigned id) {
    for (unsigned i=0; i<u16(g+6); ++i) {
        const uint8_t *e=g+SECTOR+24*i;
        if (u16(e)==id) return e;
    }
    return NULL;
}
// The planner appends sector-aligned blocks in book/card order in each partition.
static const uint8_t *block(uint32_t used[2], unsigned part, const uint8_t *ref) {
    uint32_t off=u32(ref), len=u32(ref+4);
    if (part>1 || !len || off!=used[part] || len>sizes[part]-off) return NULL;
    used[part]+=aligned(len);
    const uint8_t *p=parts[part]+off;
    return crc(0,p,len)==u32(ref+8) ? p : NULL;
}
static bool directory(const uint8_t *d, const uint8_t *g) {
    unsigned count=u16(d+6), bill=u32(d+40);
    if (!count || count>STORY_BOOKS || !header(d,"HSD2",48+48*count,16) || !u32(d+8) ||
        u32(d+20)!=COMMIT || u32(d+44) || !d[24] || memcmp(d+24,g+40,16) ||
        u32(d+12)!=u32(g+8) || bill>V2_INSTALL_HARD_CAP || V2_BOOKS_TOTAL-bill<V2_INSTALL_RESERVE_MIN) return false;
    for (unsigned i=48+48*count; i<SECTOR; ++i) if (d[i]!=255) return false;
    for (unsigned i=24; i<40; ++i) {
        unsigned c=d[i];
        if ((!c && i<39 && d[i+1]) || (c && !(c>='A' && c<='Z') && !(c>='a' && c<='z') &&
            !(c>='0' && c<='9') && c!='_' && c!='-')) return false;
    }
    uint32_t used[]={2*SECTOR,0};
    bool split=false;
    for (unsigned i=0; i<count; ++i) {
        const uint8_t *e=d+48+48*i;
        unsigned id=u16(e), n=u16(e+4), level=e[2], len=u32(e+32);
        if (!id || !level || level>2 || n<2 || n>STORY_CAPACITY+1 || u16(e+6)>1 ||
            u32(e+12)!=32+32*n || u32(e+40) || u32(e+44)) return false;
        for (unsigned j=0; j<i; ++j) if (library.book[j].id==id) return false;
        unsigned before_a=used[0], before_b=used[1];
        const uint8_t *t=block(used,e[3],e+8);
        const uint8_t *text=block(used,u32(e+24),e+28);
        if (!t || !text || !header(t,"BKC2",32+32*n,16) || u16(t+6)!=id || u16(t+8)!=level ||
            u16(t+10)!=n || u32(t+12)!=32 || u32(t+20) || u32(t+24) || u32(t+28)) return false;
        bool voiced=false;
        unsigned pos=0, cost=aligned(32+32*n)+aligned(len);
        for (unsigned j=0; j<n; ++j) {
            const uint8_t *r=t+32+32*j;
            unsigned size=u16(r+8), pic=u16(r+10), audio=u32(r+20);
            unsigned flags=(j?0:4)|(pic==65535?0:2)|(audio?1:0);
            if (u16(r)!=j || u16(r+2)!=flags || u32(r+4)!=pos || size>len-pos ||
                !valid_text(text+pos,size) || crc(0,text+pos,size)!=u32(r+28) ||
                (pic!=65535 && !image(g,pic)) || u32(r+12)!=r[12]) return false;
            pos+=size;
            if (audio) {
                if (!block(used,r[12],r+16)) return false;
                cost+=aligned(audio);
                voiced=true;
            } else if (r[12]!=255 || u32(r+16) || u32(r+24)) return false;
        }
        if (pos!=len || voiced!=u16(e+6)) return false;
        if (cost>sizes[0]-before_a && cost>sizes[1]-before_b) split=true;
        library.book[i]=(story_book_t){id,level,n-1,u32(e+20),t,text};
    }
    if (bill!=used[0]+(split ? sizes[1] : used[1])) return false;
    library.count=count;
    memcpy(library.role,d+24,16);
    library.gallery=g;
    return true;
}
#define ANIMATION_OFFSET 0x27000u
#define PROFILE_BYTES (SECTOR + 240u * 320u * 2u)

static void mount_animation(const uint8_t *p, size_t available, uint32_t base_crc) {
    if (available<64 || memcmp(p,"ANM2",4) || u16(p+4)!=2) return;
    unsigned count=p[6], len=u32(p+8), pos=64+16*count;
    if (!count || count>8 || p[7]<3 || p[7]>5 || len<pos || len>0x15000 || len>available ||
        u32(p+16)!=base_crc || u32(p+20) || u32(p+24) || u32(p+28) || u16(p+32)) return;
    uint32_t c=crc(crc(0,p,12),(const uint8_t *)"\0\0\0",4);
    if (crc(c,p+16,len-16)!=u32(p+12)) return;

    story_animation_t anim={.count=count,.fps=p[7]};
    for (unsigned i=0;i<16;++i) anim.palette[i]=u16(p+32+2*i);
    for (unsigned i=0;i<count;++i) {
        const uint8_t *e=p+64+16*i;
        unsigned x=u16(e), y=u16(e+2), w=u16(e+4), h=u16(e+6), frames=e[8];
        if (!w || !h || x+w>240 || (x+w>52 && x<188) || y<70 || y+h>220 ||
            frames<2 || frames>4 || e[9] || u16(e+10) || u32(e+12)!=pos) return;
        for (unsigned j=0;j<i;++j) {
            const story_slot_t *s=&anim.slot[j];
            if (x<s->x+s->w && s->x<x+w && y<s->y+s->h && s->y<y+h) return;
        }
        anim.slot[i]=(story_slot_t){p+pos,x,y,w,h,frames};
        pos+=frames*((w*h+1)/2);
        if (pos>len) return;
    }
    if (pos==len) library.animation=anim;
}

#ifdef ESP_PLATFORM
static const uint8_t *map(const char *label, unsigned subtype, unsigned address, unsigned size) {
    const esp_partition_t *p=esp_partition_find_first(ESP_PARTITION_TYPE_DATA,subtype,label);
    const void *data=NULL;
    esp_partition_mmap_handle_t handle;
    if (!p || p->address!=address || p->size!=size ||
        esp_partition_mmap(p,0,size,ESP_PARTITION_MMAP_DATA,&data,&handle)!=ESP_OK) return NULL;
    return data;
}
bool story_mount(void) {
    const uint8_t *a=map("books_a",0x53,V2_PART_BOOKS_A_START,V2_PART_BOOKS_A_SIZE);
    const uint8_t *b=map("books_b",0x54,V2_PART_BOOKS_B_START,V2_PART_BOOKS_B_SIZE);
    const uint8_t *g=map("role_art",0x50,V2_PART_ROLE_ART_START,V2_ROLE_ART_TOTAL);
    const size_t profile_size=V2_PART_PROFILE_SIZE;
    const uint8_t *p=map("profile",0x51,V2_PART_PROFILE_START,profile_size);
#else
bool story_mount(const uint8_t *a,const uint8_t *b,const uint8_t *g,const uint8_t *p) {
    // Legacy callers supply only a PRF2 header sector and bitmap.
    return story_mount_sized(a,b,g,p,PROFILE_BYTES);
}
bool story_mount_sized(const uint8_t *a,const uint8_t *b,const uint8_t *g,
                       const uint8_t *p,size_t profile_size) {
#endif
    library=(story_library_t){0};
    if (p && profile_size>=PROFILE_BYTES && header(p,"PRF2",28,16) && u16(p+6)<=1 &&
        u32(p+8)==153600 && u32(p+20)==COMMIT && !u32(p+24)) {
        library.profile=(const uint16_t *)(p+SECTOR);
        library.show=p[6];
        uint32_t base_crc=crc(0,p+SECTOR,153600);
        if (base_crc==u32(p+12) && profile_size>ANIMATION_OFFSET)
            mount_animation(p+ANIMATION_OFFSET,profile_size-ANIMATION_OFFSET,base_crc);
    }
    if (!a || !b || !gallery_valid(g)) return false;
    parts[0]=a; parts[1]=b;
    unsigned first=u32(a+SECTOR+8)>u32(a+8);
    if (directory(a+first*SECTOR,g) || directory(a+(1-first)*SECTOR,g)) return true;
    memset(library.book,0,sizeof(library.book));
    return false;
}
static const uint8_t *record(unsigned book,unsigned card) {
    if (!book || book>library.count || card>library.book[book-1].count) return NULL;
    return library.book[book-1].table+32+32*card;
}
uint8_t story_level_slot(void) { return 1; }
uint8_t story_total(uint16_t book) { return book && book<=library.count ? library.book[book-1].count : 0; }
const char *story_title(uint16_t book) { return story_total(book) && library.book[book-1].level==2 ? "HSK 2" : "HSK 1"; }
static const char *next(const char *p) { return p+strlen(p)+1; }
const story_card_t *story_card(uint16_t book,uint16_t id) {
    static story_card_t card;
    const uint8_t *r=record(book,id);
    if (!r) return NULL;
    card.zh=(const char *)library.book[book-1].text+u32(r+4);
    card.en=next(card.zh); card.gloss=next(card.en); card.pinyin=next(card.gloss);
    return &card;
}
const char *story_category(uint16_t book,uint16_t id) {
    const story_card_t *c=story_card(book,id);
    return c ? next(c->pinyin) : "";
}
const uint16_t *story_picture(unsigned book,unsigned card,unsigned *width,unsigned *height) {
    const uint8_t *r=record(book,card);
    const uint8_t *e=r ? image(library.gallery,u16(r+10)) : NULL;
    if (!e) return NULL;
    *width=u16(e+2); *height=u16(e+4);
    return (const uint16_t *)(library.gallery+u32(library.gallery+24)+u32(e+8));
}
static bool read_clip(void *ctx,uint32_t pos,void *dst,size_t n) {
    memcpy(dst,(const uint8_t *)ctx+pos,n);
    return true;
}
bool story_audio(uint16_t book,uint16_t card,vp_mount_t *pack,vp_blob_t *clip) {
    const uint8_t *r=record(book,card);
    if (!r || r[12]>1) return false;
    unsigned part=r[12];
    *pack=(vp_mount_t){.io={(void *)parts[part],sizes[part],read_clip},.rate=8000,.codec=VP_MULAW,.length=sizes[part]};
    *clip=(vp_blob_t){u32(r+16),u32(r+20),u32(r+24)};
    return crc(0,parts[part]+clip->offset,clip->length)==clip->crc;
}
