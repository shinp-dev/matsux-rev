
#define main edax_original_main
#include "all.c"
#undef main
#include <inttypes.h>

static void put_move(const int move) {
  if (move == PASS) fputs("PS",stdout);
  else if (move == NOMOVE) fputs("--",stdout);
  else printf("%c%c",'A'+move%8,'1'+move/8);
}
int main(int argc, char **argv){
  if(argc!=2) return 2;
  options.n_task=1; options.hash_table_size=19; options.verbosity=0;
  options.can_ponder=false; options.book_allowed=false; options.level=60;
  options.eval_file=string_duplicate(argv[1]); options_bound();
  edge_stability_init(); statistics_init(); eval_open(options.eval_file); search_global_init();
  alignas(64) Search s={0}; search_init(&s);
  char line[256];
  while(fgets(line,sizeof(line),stdin)){ if (strncmp(line,"RESET",5)==0){search_cleanup(&s);puts("OK");fflush(stdout);continue;}
    if (strspn(line,"XO-")!=64 || line[64]!=' ' || (line[65]!='X' && line[65]!='O')) {
       fputs("{\"error\":\"bad OBF\"}\n",stdout); fflush(stdout); continue;
    }
    alignas(64) Board board;
    int turn=board_set(&board,line);
    search_set_board(&s,&board,turn);
    search_set_level(&s,60,s.n_empties);
    s.options.depth=s.n_empties; s.options.selectivity=NO_SELECTIVITY;
    s.options.multipv_depth=60;
    search_set_move_time(&s,TIME_MAX); search_run(&s);
    const Result *r=s.result;
    printf("{\"move\":\""); put_move(r->move);
    printf("\",\"score\":%d,\"depth\":%d,\"exact\":%s,\"ms\":%" PRId64 ",\"scores\":{",r->score,r->depth,
       s.stop==STOP_END && r->depth==s.n_empties && r->selectivity==NO_SELECTIVITY ? "true":"false",(int64_t)r->time);
    if(r->move==PASS||r->move==NOMOVE){ putchar('"'); put_move(r->move); printf("\":%d",r->score); }
    else { const Move *m; bool first=true; foreach_move(m,&s.movelist){
       if(!first) putchar(','); first=false; putchar('"'); put_move(m->x); printf("\":%d",m->score);
    }}
    puts("}}"); fflush(stdout);
  }
  search_free(&s); eval_close(); options_free(); return 0;
}
