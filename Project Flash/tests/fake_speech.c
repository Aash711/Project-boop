// A stand-in for the part of iPadOS that speaks, so the voice code can be tested on Linux.
#include <stdio.h>
#include <string.h>
static char last[999]; static char*ids[]={"com.apple.eloquence.en-US.Eddy","com.apple.voice.compact.en-GB.Daniel","com.apple.voice.premium.en-GB.Malcolm","com.apple.voice.enhanced.en-US.Evan","com.apple.voice.compact.it-IT.Alice"};
static char*nm[]={"Eddy","Daniel","Jamie (Premium)","Evan (Enhanced)","Alice"};static char*lg[]={"en-US","en-GB","en-GB","en-US","it-IT"};static long ql[]={1,1,3,2,1};
void*objc_getClass(const char*n){return (void*)n;} void*sel_registerName(const char*n){return (void*)strdup(n);}
void*objc_msgSend(void*s,const char*sel,void*a,void*b,long c){
 if(!strcmp(sel,"count"))return (void*)5; if(!strcmp(sel,"objectAtIndex:"))return (void*)(long)((long)a+1);
 long i=(long)s-1; if(!strcmp(sel,"language"))return lg[i]; if(!strcmp(sel,"identifier"))return ids[i]; if(!strcmp(sel,"name"))return nm[i]; if(!strcmp(sel,"quality"))return (void*)ql[i];
 if(!strcmp(sel,"UTF8String"))return s; if(!strcmp(sel,"stringWithUTF8String:"))return strdup(a); if(!strcmp(sel,"voiceWithIdentifier:")||!strcmp(sel,"setVoice:")){fprintf(stderr,"%s %s\n",sel,(char*)a);return a;}
 if(!strcmp(sel,"isSpeaking")||!strcmp(sel,"stopSpeakingAtBoundary:"))return 0; if(!strcmp(sel,"initWithString:")){strcpy(last,a);return last;}
 if(!strncmp(sel,"performSelector",15)){fprintf(stderr,"SPEAK via %s: %s\n",(char*)a,(char*)b);return 0;}
 return s;}
