// Read-only Edax 4.6 official book lookup. GPL-3.0-or-later.
// cc -std=c17 -D_GNU_SOURCE -O3 -ffast-math -DNDEBUG -march=x86-64-v3 -I/path/to/edax/src probe.c -lm -pthread -o probe
#include <stdio.h>
#define printf(...) fprintf(stderr,__VA_ARGS__)
#define main edax_original_main
#include "all.c"
#undef main
#undef printf
int main(int argc,char **argv) {
    if(argc!=2)return 2;
    FILE *f=fopen(argv[1],"rb");
    unsigned char head[42];unsigned expected=0;
    if(!f || fread(head,1,sizeof head,f)!=sizeof head || memcmp(head,"XADEKOOB\4",9))return 3;
    fclose(f);memcpy(&expected,head+38,4);if(!expected)return 4;
    options.n_task=1;options.can_ponder=false;options.book_allowed=true;options.verbosity=0;options.level=60;
    options_bound();edge_stability_init();statistics_init();search_global_init();
    Book b={0};book_load(&b,argv[1]);
    fprintf(stderr,"Edax v%d.%d book %d-%02d-%02d, nodes=%d (expected %u) level=%d depth=%d randomness=0\n",VERSION,RELEASE,b.date.year,b.date.month,b.date.day,b.n_nodes,expected,b.options.level,61-b.options.n_empties);
    if(b.n_nodes != expected)return 5;
    char line[256];
    while(fgets(line,sizeof line,stdin)){
        if(strlen(line)<68 || strspn(line,"XO-")!=64 || line[64]!=' '||line[65]!='X')return 6;
        alignas(64) Board board; board_set(&board,line);
        random_seed(&b.random,strtoull(line+67,NULL,10));
        Move m={0};
        bool found=book_get_random_move(&b,&board,&m,0);
        if(found && m.x>=0 && m.x<64){
            if(!(board_get_moves(&board)&(1ULL<<m.x)))return 7;
            printf("%c%c %d\n",'A'+m.x%8,'1'+m.x/8,m.score);
        }else printf("-- %d\n",found?1:0);
        fflush(stdout);
    }
    return 0;
}
