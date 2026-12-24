import QtQuick

// Pixel enamel, drawn at an integral scale for the Head sidebar.
Canvas {
    implicitWidth: 40
    implicitHeight: 44
    onPaint: {
        const ctx = getContext("2d");
        const ink = {o:"#0d0d14", b:"#8a5839", g:"#e4ab5d", l:"#fff0af", s:"#938ba3", w:"#ded6cd", p:"#705075", r:"#c26378", m:"#8bdbc2"};
        const rows = [
            "        oo          ",
            "      oorroooo      ",
            "     orrppprrro     ",
            "    orpoooolgro     ",
            "   oro owwwwgsoo    ",
            "   oo owllwsgssso   ",
            "  oo owllwwsgssso   ",
            "     owllwwsgssso   ",
            "    olggggggggggbo  ",
            "     oooooooooooo   ",
            "     ommmoogommoo   ",
            "     owoowogossoo   ",
            "     owwwwogossso   ",
            "     owowwogososo   ",
            "     owowwogososo   ",
            "     owwwwogossso   ",
            "      owwwwgssoo    ",
            "       owwsgsoo     ",
            "        oosgo       ",
            "          oo        "
        ];
        ctx.clearRect(0,0,width,height);
        for (let y=0;y<rows.length;y++)
            for (let x=0;x<rows[y].length;x++) {
                const c = ink[rows[y][x]];
                if (c) {
                    ctx.fillStyle = c;
                    ctx.fillRect(x*2,y*2,2,2);
                }
            }
    }
}
