(function (local) {
    var project = app.project;
    var active = project.activeItem;
    var focus = active instanceof CompItem ? active.id : null;
    var nodes = [];
    var edges = [];
    var neighbors = {};
    if (focus !== null) neighbors[focus] = true;
    for (var i = 1; i <= project.numItems; i++) {
        var item = project.item(i);
        if (item.typeName === "Folder") continue;
        nodes.push({id: item.id, name: item.name, type: item.typeName});
        if (!(item instanceof CompItem)) continue;
        for (var j = 1; j <= item.numLayers; j++) {
            var layer = item.layer(j);
            var source = layer.source;
            if (!source || (local && item.id !== focus && source.id !== focus)) continue;
            edges.push({comp: item.id, layer: layer.id, name: layer.name, index: j,
                        source: source.id, inPoint: layer.inPoint, outPoint: layer.outPoint,
                        startTime: layer.startTime, stretch: layer.stretch});
            neighbors[item.id] = true;
            neighbors[source.id] = true;
        }
    }
    if (local) nodes = nodes.filter(function (node) { return neighbors[node.id] === true; });
    return {scope: local ? "active" : "project", activeComp: focus, nodes: nodes, edges: edges};
})
