const decompositionForm = document.getElementById('decomposition-form');
if (decompositionForm) {
  const submitPlan = decompositionForm.querySelector('button[type="submit"]');
  const progress = document.getElementById('decomposition-progress');

  decompositionForm.addEventListener('submit', () => {
    submitPlan.disabled = true;
    progress.hidden = false;
  });

  window.addEventListener('pageshow', () => {
    submitPlan.disabled = false;
    progress.hidden = true;
  });
}

document.querySelector('[data-decomposition-focus]')?.focus();

function setupTaskPlanViews() {
  const viewLinks = [...document.querySelectorAll('.decomposition-view-nav a')];
  if (!viewLinks.length) return;

  const graphPane = document.getElementById('decomposition-graph');
  const graphCanvas = document.getElementById('decomposition-graph-canvas');
  let network;

  function renderGraph() {
    if (network) {
      network.redraw();
      return;
    }
    if (!window.vis?.Network) {
      graphCanvas.textContent = '图形组件暂未加载，可以查看下方的任务依赖关系表。';
      return;
    }

    const { ids, titles, dependencies } = JSON.parse(document.getElementById('decomposition-graph-data').textContent);
    const { edges, levels, critical_path: criticalPath } = dependencies;
    const criticalNodes = new Set(criticalPath);
    const criticalParent = new Map(criticalPath.slice(1).map((id, index) => [id, criticalPath[index]]));
    const columns = new Map();
    const unique = new Map(ids.map((id, index) => [id, titles[index]]));
    for (const id of unique.keys()) {
      const level = levels[id] ?? 0;
      if (!columns.has(level)) columns.set(level, []);
      columns.get(level).push(id);
    }
    const nodes = [];
    for (const [level, column] of columns) {
      column.forEach((id, index) => {
        nodes.push({
          id,
          label: `${id}\n${unique.get(id)}`,
          x: level * 205,
          y: (index - (column.length - 1) / 2) * 108,
          color: criticalNodes.has(id) ? { background: '#eeebff', border: '#6d4de5' } : undefined,
        });
      });
    }
    const connections = edges.filter(edge => unique.has(edge.source) && unique.has(edge.target)).map(edge => {
      const onCriticalPath = criticalParent.get(edge.target) === edge.source;
      return { from: edge.source, to: edge.target, color: onCriticalPath ? '#6d4de5' : '#a0aec5', width: onCriticalPath ? 2.5 : 1.25 };
    });

    network = new window.vis.Network(graphCanvas, { nodes, edges: connections }, {
      physics: false,
      nodes: {
        shape: 'box', fixed: true, margin: 10, widthConstraint: { maximum: 124 },
        font: { face: 'system-ui', size: 16, color: '#27344c' },
        color: { background: '#fff', border: '#c4cee0' },
      },
      edges: { arrows: 'to', smooth: { type: 'cubicBezier', forceDirection: 'horizontal', roundness: 0.35 } },
      interaction: { dragNodes: false, hover: true, zoomView: true },
    });
    network.on('click', ({ nodes: selected }) => {
      if (selected.length) {
        window.location.hash = `decomposition-task-${selected[0]}`;
      }
    });
    requestAnimationFrame(() => {
      if (!graphPane.hidden) network.fit({ animation: false });
    });
  }

  function showView(id) {
    for (const link of viewLinks) {
      const selected = link.hash === `#${id}`;
      document.getElementById(link.hash.slice(1)).hidden = !selected;
      if (selected) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
    if (!graphPane.hidden) renderGraph();
  }

  function showLocation() {
    let id = window.location.hash.slice(1);
    try { id = decodeURIComponent(id); } catch (error) {
      if (!(error instanceof URIError)) throw error;
    }
    const target = document.getElementById(id);
    const view = target?.closest('.decomposition-view');
    if (!view) return;
    showView(view.id);
    if (target.matches('.decomposition-document-task')) target.open = true;
    requestAnimationFrame(() => target.scrollIntoView({ block: 'start' }));
  }

  for (const link of viewLinks) {
    link.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      history.replaceState(history.state, '', link.hash);
      showView(link.hash.slice(1));
    });
  }
  for (const button of graphPane.querySelectorAll('[data-graph-action]')) {
    button.addEventListener('click', () => {
      if (!network) return;
      const action = button.dataset.graphAction;
      if (action === 'fit') network.fit({ animation: false });
      else {
        const scale = network.getScale() * (action === 'zoom-in' ? 1.25 : 0.8);
        network.moveTo({ scale: Math.max(0.15, Math.min(3, scale)), animation: false });
      }
    });
  }
  window.addEventListener('hashchange', showLocation);
  showView('decomposition-wbs');
  showLocation();
}

setupTaskPlanViews();
