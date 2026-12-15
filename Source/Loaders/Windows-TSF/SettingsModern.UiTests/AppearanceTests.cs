using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Threading;
using System.Xml.Linq;
using KeyKeySettings;

#pragma warning disable WPF0001
internal static partial class Program
{
    private static double Lightness(Color c)
    {
        static double Linear(byte b) { var x = b / 255.0; return x <= .04045 ? x / 12.92 : Math.Pow((x + .055) / 1.055, 2.4); }
        return .2126 * Linear(c.R) + .7152 * Linear(c.G) + .0722 * Linear(c.B);
    }

    private static double ColorContrast(Color a, Color b)
        => (Math.Max(Lightness(a), Lightness(b)) + .05) / (Math.Min(Lightness(a), Lightness(b)) + .05);

    private static Color BackgroundBehind(DependencyObject element)
    {
        for (var current = element; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            var brush = current switch { Border b => b.Background, Panel p => p.Background, Control c => c.Background, _ => null };
            if (brush is SolidColorBrush { Color.A: 255 } solid) return solid.Color;
        }
        throw new InvalidOperationException("Popup has no opaque background");
    }

    private static void DrainLayout()
        => Dispatcher.CurrentDispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);

    private static void ReviewPopup(int seconds)
    {
        // Optional native visual review; default CTest runs never pause.
        var frame = new DispatcherFrame();
        var timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(seconds) };
        timer.Tick += (_, _) => { timer.Stop(); frame.Continue = false; };
        timer.Start(); Dispatcher.PushFrame(frame);
    }

    private static void VerifyAppearance(MainWindow window, string directory)
    {
        var theme = Control<ComboBox>(window, "CandidateTheme");
        var highlight = Control<ComboBox>(window, "HighlightColor");
        Check(theme.SelectedIndex == 0 && theme.Items.Count == 3, "Candidate theme must default to Windows");
        highlight.SelectedIndex = 1;
        foreach (var index in new[] { 1, 2, 0 })
        {
            theme.SelectedIndex = index;
            Check(!App.Updater.CanShutdown, "Theme change did not protect unsaved settings");
            Control<Button>(window, "ApplyButton").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Check(Control<TextBlock>(window, "Status").Text == "設定已套用", "Candidate theme Apply failed");
            var loader = XDocument.Load(Path.Combine(directory, "com.polobread.chichi77-keykey.windows.plist"));
            Check(Value(loader, "CandidateWindowTheme") == new[] { "system", "light", "dark" }[index] &&
                Value(loader, "HighlightColor") == "Green", "Theme changed the selected color family");
            var reopened = new MainWindow();
            Check(Control<ComboBox>(reopened, "CandidateTheme").SelectedIndex == index &&
                Control<ComboBox>(reopened, "HighlightColor").SelectedIndex == 1, "Theme/color did not reopen correctly");
            reopened.Close();
        }
        // Use the product's actual ComboBox style in an isolated WPF HWND.
        // This loads real popup templates without loading MainWindow/updater.
        var style = (Style)window.FindResource(typeof(ComboBox));
        var reviewSeconds = int.TryParse(Environment.GetEnvironmentVariable("KEYKEY_TEST_APPEARANCE_REVIEW_SECONDS"), out var seconds)
            ? Math.Clamp(seconds, 0, 60) : 0;
        foreach (var dark in new[] { false, true })
        {
            var host = new Window { ThemeMode = dark ? ThemeMode.Dark : ThemeMode.Light,
                Title = dark ? "KeyKey 深色選單測試" : "KeyKey 淺色選單測試",
                Left = reviewSeconds == 0 ? -32000 : SystemParameters.WorkArea.Left + 30,
                Top = reviewSeconds == 0 ? -32000 : SystemParameters.WorkArea.Top + 30,
                Width = 420, Height = 280, ShowActivated = reviewSeconds > 0, ShowInTaskbar = reviewSeconds > 0 };
            var panel = new StackPanel { Margin = new Thickness(20) };
            var box = new ComboBox { Style = style, ItemsSource = highlight.ItemsSource, SelectedIndex = 0 };
            panel.Children.Add(new TextBlock { Text = dark ? "深色下拉選單" : "淺色下拉選單" });
            panel.Children.Add(box);
            host.Content = panel;
            host.Show(); DrainLayout();
            try
            {
                foreach (var items in new[] { highlight.ItemsSource, Control<ComboBox>(window, "CandidateScale").ItemsSource,
                    theme.ItemsSource, Control<ComboBox>(window, "PhoneticLayout").ItemsSource,
                    Control<ComboBox>(window, "CandidateSelectionKeys").ItemsSource,
                    Control<ComboBox>(window, "CangjiePunctuation").ItemsSource, new[] { "ㄋㄧˇ", "ㄋㄧˊ" } })
                {
                    box.ItemsSource = items; box.SelectedIndex = 0; box.IsDropDownOpen = true; DrainLayout();
                    var popup = (Popup)box.Template.FindName("PART_Popup", box);
                    Check(popup.IsOpen && popup.Child is FrameworkElement, "Real ComboBox popup did not open");
                    var item = (ComboBoxItem)box.ItemContainerGenerator.ContainerFromIndex(1);
                    Check(item is not null && item.ActualHeight > 0, "Dropdown item was missing or clipped");
                    var foreground = ((SolidColorBrush)item!.Foreground).Color;
                    var background = BackgroundBehind(item);
                    Check(ColorContrast(foreground, background) >= 4.5, "Dropdown text is unreadable against popup background");
                    Check(dark ? Lightness(background) < .2 : Lightness(background) > .7, "Popup did not follow light/dark theme");
                    box.SelectedIndex = 1; DrainLayout();
                    Check(item.IsSelected, "Dropdown selection did not follow selected index");
                    box.IsDropDownOpen = false;
                }
                box.ItemsSource = highlight.ItemsSource; box.SelectedIndex = 0;
                foreach (var scale in new[] { 1.0, 1.5, 2.0 })
                {
                    box.LayoutTransform = new ScaleTransform(scale, scale);
                    box.IsDropDownOpen = true; DrainLayout();
                    var popup = (Popup)box.Template.FindName("PART_Popup", box);
                    Check(popup.IsOpen && ((FrameworkElement)popup.Child).ActualHeight > 0, "Scaled dropdown was missing");
                    box.IsDropDownOpen = false;
                }
                box.LayoutTransform = Transform.Identity;
                box.IsEnabled = false; DrainLayout();
                Check(box.Foreground is SolidColorBrush, "Disabled dropdown lost its theme foreground");
                if (reviewSeconds > 0)
                {
                    box.IsEnabled = true; box.IsDropDownOpen = true; DrainLayout();
                    Console.WriteLine(host.Title + " ready for native visual review");
                    ReviewPopup(reviewSeconds);
                }
            }
            finally { box.IsDropDownOpen = false; host.Close(); }
        }
        Console.WriteLine("Candidate theme/color Apply/reopen and native WPF light/dark popup contrast passed");
    }
}
#pragma warning restore WPF0001
