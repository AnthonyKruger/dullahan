import QtQuick

// A low-resolution night watch scene. The sidebar clips it at compact heights.
Canvas {
    onPaint: {
        const ctx = getContext("2d");
        ctx.clearRect(0,0,width,height);
        ctx.save();
        ctx.scale(2,2);
        const box = (x,y,w,h,c) => {ctx.fillStyle=c;ctx.fillRect(x,y,w,h);};
        const w=Math.ceil(width/2);
        for (let i=0;i<25;i++) box((i*53+8)%w,(i*i*17)%31,1,1,i%4?"#75647b":"#e6c47b");
        for(let y=-8;y<=8;y++) {
            let dx=Math.floor(Math.sqrt(68-y*y));
            box(79-dx,15+y,2*dx+1,1,"#e5bd7c");
            if(y<6) box(76-dx,13+y,2*dx+1,1,"#191925");
        }
        for (let x=0;x<w;x++) {
            let y=Math.floor(37+Math.sin(x*.13)*5+Math.cos(x*.32)*2);
            box(x,y,1,62-y,"#43374a");
            y=Math.floor(44+Math.sin(x*.09-1)*7+Math.cos(x*.24)*2);
            box(x,y,1,62-y,"#302b40");
        }
        const wall="#100f1c";
        const tower=(x,y) => {
            box(x,y,7,52-y,wall);
            box(x-1,y,9,3,wall);
            for(let i=0;i<5;i++) box(x-1+i,y-2*i-1,9-2*i,2,"#584052");
            box(x+3,y-16,1,8,wall);
            box(x+4,y-16,6,2,"#b96257");
            box(x+4,y-14,4,1,"#7c3f4d");
            box(x+3,y+4,1,3,"#ffcf77");
        };
        tower(23,30);tower(36,38);tower(13,41);
        box(14,44,29,9,wall);
        for(let x=14;x<43;x+=4) box(x,42,2,3,wall);
        for(let x=0;x<w;x++) {
            const y=Math.floor(52+Math.sin(x*.09-1)*-4+Math.cos(x*.18)*2);
            box(x,y,1,64-y,wall);
            if(x%5===0 && (x>45 || x<11))
                for(let n=0;n<4;n++) box(x-n,y-9-(x%7)+n*3,1+2*n,5,wall);
        }
        ctx.restore();
    }
}
