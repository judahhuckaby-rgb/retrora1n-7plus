/*
 * Skeuse - iOS 6.1.4 on iPhone SE (1st gen, A9).
 * Copyright (C) 2026  KiwiOnGit
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

typedef long ssize_t; typedef unsigned long size_t;
int socket(int,int,int); int connect(int,const void*,unsigned); ssize_t read(int,void*,size_t); ssize_t write(int,const void*,size_t);
size_t strlen(const char*); void *memset(void*,int,size_t); void *memcpy(void*,const void*,size_t); long time(long*); int atoi(const char*);
struct pollfd { int fd; short events, revents; }; int poll(struct pollfd*, unsigned, int);
int main(int argc, char **argv){
  if(argc<2){ write(1,"usage: tidctl CMD [secs]\n",25); return 2; }
  int fd=socket(1,1,0); struct { unsigned char len, fam; char path[104]; } sa; memset(&sa,0,sizeof sa);
  const char *P="/var/run/skeuse_touchid.sock"; sa.fam=1; memcpy(sa.path,P,strlen(P)); sa.len=sizeof sa;
  if(connect(fd,&sa,sizeof sa)){ write(1,"connect failed\n",15); return 1; }
  write(fd,argv[1],strlen(argv[1])); write(fd,"\n",1);
  long end=time(0)+(argc>2?atoi(argv[2]):2); char b[512];
  while(time(0)<end){ struct pollfd p={fd,1,0}; if(poll(&p,1,500)>0){ ssize_t n=read(fd,b,sizeof b); if(n<=0) break; write(1,b,n); } }
  return 0; }
