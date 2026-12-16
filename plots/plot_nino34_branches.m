function varargout = plot_nino34_branches(dataDir, opts)
%PLOT_NINO34_BRANCHES Monthly Nino3.4 index of every case in each ENSO-MCB lineage.
%   PLOT_NINO34_BRANCHES(DATADIR) reads the CSV files extract_nino34_plot_data.py
%   wrote to DATADIR and draws one panel per lineage, as in
%   plots/Example_plot_ENSO.jpeg:
%
%     - each case of a lineage in its own color, in branch order;
%     - solid where MCB is off, dotted over each branch's MCB period
%       (June through February);
%     - a shaded band, in the parent case's color, where each branch
%       overlaps its parent (see Highlight);
%     - dashed lines at +/- the threshold (El Nino: +; La Nina: -).
%
%   The index is the monthly Nino3.4 SST anomaly from a rolling 30-year
%   climatology of the lineage's CESM2-LE member, the same baseline as the
%   DJF check (see extract_nino34_plot_data.py).
%
%   FIG = PLOT_NINO34_BRANCHES(DATADIR, Name=Value) also takes:
%     Lineages  - lineage names to plot, top to bottom, e.g.
%                 ["enso_mcb_1011" "enso_mcb_1031"] (default: every
%                 <lineage>_cases.csv in DATADIR, in name order)
%     Highlight - "djf" (default) shades the DJF season (Dec-Feb) whose
%                 event started each branch; "overlap" shades the whole
%                 June-February period the parent and branch both ran;
%                 "none" draws no bands
%     Threshold - event threshold magnitude in degrees C (default 1)
%     XLim      - [firstYear lastYear] (default [2030 2060], whatever years
%                 the runs cover; [] fits the axis to the data instead)
%     YLim      - (default [-5 5])
%     Title     - (default "Monthly Nino3.4 index, SSP3-7.0")
%     OutFile   - also save the figure here, e.g. "nino34.png" or "nino34.pdf"
%
%   Example:
%     plot_nino34_branches("nino34_plot_data", OutFile="nino34.png")

arguments
    dataDir (1,1) string
    opts.Lineages (1,:) string = string.empty(1, 0)
    opts.Highlight (1,1) string {mustBeMember(opts.Highlight, ["djf", "overlap", "none"])} = "djf"
    opts.Threshold (1,1) double {mustBePositive} = 1
    opts.XLim double = [2030 2060]
    opts.YLim (1,2) double = [-5 5]
    opts.Title (1,1) string = "Monthly Nino3.4 index, SSP3-7.0"
    opts.OutFile string = string.empty
end

lineages = opts.Lineages;
if isempty(lineages)
    listing = dir(fullfile(dataDir, "*_cases.csv"));
    if isempty(listing)
        error("plot_nino34_branches:noData", "No *_cases.csv files in %s", dataDir);
    end
    lineages = sort(erase(string({listing.name}), "_cases.csv"));
end

n = numel(lineages);
panels = cell(1, n);
for k = 1:n
    panels{k} = readLineage(dataDir, lineages(k));
end

% Two lineages started from the same CESM2-LE member get the lineage name
% in their titles too, so the panels can be told apart.
labels = cellfun(@(p) p.label, panels);
for k = 1:n
    if sum(labels == labels(k)) > 1
        panels{k}.label = labels(k) + " (" + lineages(k) + ")";
    end
end

xl = opts.XLim;
if isempty(xl)
    xs = cell2mat(cellfun(@(p) monthCenter(p.data.year, p.data.month), panels, ...
        "UniformOutput", false)');
    xl = [floor(min(xs)), ceil(max(xs))];
end

fig = figure("Color", "w", "Position", [50 50 1900 440 * n + 60]);
layout = tiledlayout(fig, n, 1, "TileSpacing", "compact", "Padding", "compact");
title(layout, opts.Title, "FontWeight", "bold", "FontSize", 22);
for k = 1:n
    drawPanel(nexttile(layout), panels{k}, xl, opts);
end

if ~isempty(opts.OutFile)
    exportgraphics(fig, opts.OutFile, "Resolution", 200);
end
if nargout > 0
    varargout{1} = fig;
end
end


function lin = readLineage(dataDir, name)
casesFile = fullfile(dataDir, name + "_cases.csv");
dataFile = fullfile(dataDir, name + "_nino34.csv");
if ~isfile(casesFile) || ~isfile(dataFile)
    error("plot_nino34_branches:noData", "Missing %s or %s", casesFile, dataFile);
end
lin.cases = readtable(casesFile, "TextType", "string", "Delimiter", ",");
lin.data = readtable(dataFile, "TextType", "string", "Delimiter", ",");
% "LE2-1011.001" -> "LE2-1011", as in the example's panel titles.
lin.label = extractBefore(lin.cases.member(1) + ".", ".");
end


function drawPanel(ax, lin, xl, opts)
% Case colors in branch order, as in plots/Example_plot_ENSO.jpeg: MATLAB's
% classic line colors, reordered. They repeat after the seventh case.
CASE_COLORS = [
    0     0.447 0.741    % blue
    0.635 0.078 0.184    % dark red
    0.466 0.674 0.188    % green
    0.494 0.184 0.556    % purple
    0.850 0.325 0.098    % orange
    0.301 0.745 0.933    % light blue
    0.929 0.694 0.125];  % yellow
BAND_ALPHA = 0.3;

cases = lin.cases;
data = lin.data;
nCases = height(cases);
colors = CASE_COLORS(mod(0:nCases - 1, size(CASE_COLORS, 1)) + 1, :);
hold(ax, "on");

% Bands first, so the lines are drawn over them. Every case after the first
% branched from the one before it.
if opts.Highlight ~= "none"
    for i = 2:nCases
        if ~(cases.mcb_months(i) > 0)
            continue
        end
        mcbYear = cases.mcb_start_year(i);
        mcbStart = mcbYear + (cases.mcb_start_month(i) - 1) / 12;
        if opts.Highlight == "djf"
            % December of the MCB start year through February of the next:
            % the season whose DJF check started this branch.
            band = mcbYear + [11 14] / 12;
        else
            band = mcbStart + [0 cases.mcb_months(i)] / 12;
        end
        patch(ax, band([1 2 2 1]), opts.YLim([1 1 2 2]), colors(i - 1, :), ...
            "FaceAlpha", BAND_ALPHA, "EdgeColor", "none");
    end
end

yline(ax, 0, "-k", "LineWidth", 1.5);
yline(ax, opts.Threshold, "--k", "LineWidth", 1.5);
yline(ax, -opts.Threshold, "--k", "LineWidth", 1.5);

for i = 1:nCases
    rows = data.case_name == cases.case_name(i);
    if ~any(rows)
        continue
    end
    [x, y, mcb] = monthlySeries(data.year(rows), data.month(rows), ...
        data.anomaly_c(rows), data.mcb(rows) == 1);
    solid = y;
    solid(mcb) = NaN;
    % The dotted line runs one month past the MCB period, so it meets the
    % solid line that continues the branch.
    dotted = y;
    dotted(~(mcb | [false; mcb(1:end - 1)])) = NaN;
    plot(ax, x, solid, "-", "Color", colors(i, :), "LineWidth", 2);
    plot(ax, x, dotted, ":", "Color", colors(i, :), "LineWidth", 2.5);
end

if height(data) == 0
    text(ax, mean(xl), 0, "no data yet", "HorizontalAlignment", "center", "FontSize", 14);
end
styleAxes(ax, xl, opts.YLim);
title(ax, lin.label, "FontSize", 16, "Interpreter", "none");
end


function [x, y, mcb] = monthlySeries(years, months, values, isMcb)
% One case's months on a continuous monthly grid, NaN where a month is
% missing, so a gap breaks the line instead of being drawn across.
index = years * 12 + months - 1;
first = min(index);
pos = index - first + 1;
y = nan(max(pos), 1);
y(pos) = values;
mcb = false(max(pos), 1);
mcb(pos) = isMcb;
x = (first + (0:max(pos) - 1)' + 0.5) / 12;
end


function x = monthCenter(years, months)
x = years + (months - 0.5) / 12;
end


function styleAxes(ax, xl, yl)
% Labeled ticks on June (the MCB start) and December of each year, J'30,
% D'30, ..., with unlabeled grid lines on March and September between them.
years = floor(xl(1)):ceil(xl(2));
june = monthCenter(years, 6);
december = monthCenter(years, 12);
[ticks, order] = sort([june, december]);
labels = [compose("J'%02d", mod(years, 100)), compose("D'%02d", mod(years, 100))];
labels = labels(order);
inRange = ticks >= xl(1) & ticks <= xl(2);
minor = sort([monthCenter(years, 3), monthCenter(years, 9)]);

xlim(ax, xl);
ylim(ax, yl);
ax.XTick = ticks(inRange);
ax.XTickLabel = labels(inRange);
ax.XTickLabelRotation = 90;
ax.XAxis.MinorTickValues = minor(minor >= xl(1) & minor <= xl(2));
ax.YTick = ceil(yl(1)):floor(yl(2));
ax.XGrid = "on";
ax.XMinorGrid = "on";
ax.YGrid = "on";
ax.MinorGridLineStyle = "-";
ax.TickDir = "in";
ax.LineWidth = 1.5;
ax.FontSize = 13;
ax.FontWeight = "bold";
ax.Box = "on";
xlabel(ax, "month");
ylabel(ax, char(176) + "C");
end
