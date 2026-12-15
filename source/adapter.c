// Benchmark adapter for unmodified Edax 4.6 and 4.7 search. GPL-3.0-or-later.
// Build: cc -std=c17 -D_GNU_SOURCE -O3 -ffast-math -DNDEBUG -march=x86-64-v3 -I/path/to/edax/src adapter.c -lm -pthread -o edbench
// Persistent simple JSONL protocol, e.g. {"board":"... X","ms":150}
// No opening, book or GUI code is invoked. Output in side-to-move perspective.
#include <stdio.h>
// Edax worker timeout diagnostics use printf even in quiet mode.
#define printf(...) fprintf(stderr,__VA_ARGS__)
#define main edax_original_main
#include "all.c"
#undef main
#undef printf
#include <errno.h>
#include <limits.h>
#include <inttypes.h>

static const char *field(const char *line, const char *name) {
    const char *p = strstr(line, name);
    if (!p) return NULL;
    p += strlen(name);
    while (isspace((unsigned char)*p)) p++;
    if (*p++ != ':') return NULL;
    while (isspace((unsigned char)*p)) p++;
    return p;
}
static long number(const char *line, const char *name, long def) {
    const char *p = field(line,name);
    if (!p) return def;
    char *end; errno=0; long v=strtol(p,&end,10);
    if (end==p || errno || !strchr(",} \r\t\n",*end)) return LONG_MIN;
    return v;
}
static const char *coord(int m, char buf[4]) {
    if(m==PASS) return "PS";
    if(m==NOMOVE) return "--";
    buf[0]=(char)('A'+m%8);buf[1]=(char)('1'+m/8);buf[2]=0;
    return buf;
}
static void reset_search(Search *s, const Board *board, int turn, int depth, int sel, int mpv, long ms) {
    search_cleanup(s);
#if RELEASE >= 7
    hash_cleanup(&s->thread_table);
#endif
    search_set_board(s,board,turn);
    search_set_level(s,60,s->n_empties);
    s->options.depth=MIN(depth,s->n_empties);
    s->options.selectivity=sel;
    s->options.multipv_depth=mpv;
    search_set_move_time(s,ms ? ms : TIME_MAX);
}
static bool finished_requested(Search *s) {
    const Result *r=s->result;
    return s->stop==STOP_END && (r->move==NOMOVE || (r->depth==s->options.depth && r->selectivity==s->options.selectivity));
}
static bool exact_root(Search *s){
    return finished_requested(s) && s->result->depth==s->n_empties &&
           s->result->selectivity==NO_SELECTIVITY && !(s->result->score&1);
}
int main(int argc, char **argv) {
    if(argc<2 || argc>4){fprintf(stderr,"Usage: edbench path/to/eval.dat [threads=1] [hashbits=19]\n");return 2;}
    options.n_task = argc>2 ? atoi(argv[2]) : 1;
    options.hash_table_size = argc>3 ? atoi(argv[3]) : 19;
    options.can_ponder=false; options.book_allowed=false;
    options.verbosity=0; options.level=60;
    options.eval_file=string_duplicate(argv[1]);
    options_bound();
    edge_stability_init(); statistics_init(); eval_open(options.eval_file);
#if RELEASE == 6
    search_global_init();
#endif
    alignas(64) Search s={0}; search_init(&s);
    random_seed(&s.random, 1);
    fprintf(stderr,"Edax %d.%d / threads=%d / hashbits=%d / no book\n", VERSION, RELEASE, options.n_task, options.hash_table_size);
    char line[8192];
    while (fgets(line,sizeof(line),stdin)) {
        const char *p=field(line,"\"board\"");
        long ms=number(line,"\"ms\"",150), depth=number(line,"\"depth\"",60),
             sel=number(line,"\"selectivity\"",5), all=number(line,"\"all\"",0), mpv=number(line,"\"mpv\"",MULTIPV_DEPTH);
        if(!p || *p!='"' || strlen(++p)<67 || strspn(p,"XO-")!=64 || p[64]!=' ' ||
           (p[65]!='X' && p[65]!='O') || p[66]!='"' || p[27]=='-' || p[28]=='-' ||
           p[35]=='-' || p[36]=='-' || ms<0 || ms>3600000 || (ms && ms<110) ||
           depth<1 || depth>60 || sel<0 || sel>5 || all<0 || all>1 || mpv<0 || mpv>60 || (all && ms)) {
            puts("{\"error\":\"invalid board or range (ms=0 or >=110; all requires ms=0)\"}");fflush(stdout);continue;
        }
        alignas(64) Board board;
        int turn=board_set(&board,p);
        reset_search(&s,&board,turn,(int)depth,(int)sel,(int)mpv,ms);
        bool finished=true,exact=true;
        int bestmove=NOMOVE, score=SCORE_MIN-1, actual_depth=s.options.depth, actual_sel=s.options.selectivity;
        uint64_t nodes=0; int64_t spent=0;
        char str[4]; int squares[64],scores[64],count=0;
        if (!all || movelist_is_empty(&s.movelist)) {
            // Normal best-move search; also handles forced pass and terminal.
            search_run(&s);
            const Result *r=s.result;
            finished=finished_requested(&s); exact=exact_root(&s);
            bestmove=r->move; score=r->score; actual_depth=r->depth; actual_sel=r->selectivity;
            nodes=(uint64_t)r->n_nodes; spent=r->time;
        } else {
            // A completed root is NOT a guarantee of correct secondary scores:
            // a forced +64 may terminate MultiPV early. Use one fresh root
            // search per child, negated once even when a child must pass.
            // Search order and tie-breaks: A1..H8 (row-major).
            const Move *m; foreach_move(m,&s.movelist) { squares[count++]=m->x; }
            for (int j=1;j<count;j++) {
                int x=squares[j],k=j;
                while(k>0 && squares[k-1]>x){squares[k]=squares[k-1];k--;}
                squares[k]=x;
            }
            for (int j=0;j<count;j++) {
                alignas(64) Board child;
                board_next(&board,squares[j],&child);
                reset_search(&s,&child,1-turn,(int)depth-1,(int)sel,(int)mpv,0);
                if (s.options.depth==0 && s.n_empties>0 && can_move(child.player,child.opponent)) {
                    scores[j]=-search_eval_0(&s);
                    exact=false;
                } else {
                    search_run(&s);
                    nodes+=(uint64_t)s.result->n_nodes; spent+=s.result->time;
                    finished=finished && finished_requested(&s);
                    exact=exact && exact_root(&s);
                    scores[j]=-s.result->score;
                }
                if(scores[j]>score){bestmove=squares[j];score=scores[j];}
            }
        }
        printf("{\"move\":\"%s\",\"score\":%d,\"depth\":%d,\"selectivity\":%d,\"nodes\":%" PRIu64 ",\"ms\":%" PRId64 ",\"finished\":%s,\"exact\":%s",
            coord(bestmove,str),score,actual_depth,actual_sel,nodes,spent,
            finished?"true":"false",exact?"true":"false");
        if(all && finished) {
            printf(",\"scores\":{");
            if(!count) printf("\"%s\":%d",coord(bestmove,str),score);
            else for (int j=0;j<count;j++) printf("%s\"%s\":%d",j?",":"",coord(squares[j],str),scores[j]);
            putchar('}');
        }
        puts("}");fflush(stdout);
    }
    search_free(&s);eval_close();options_free();return 0;
}
