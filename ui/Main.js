Ext.define('SYNO.SDS.MSSQLBackup.Instance', {
    extend: 'SYNO.SDS.AppInstance',
    appWindowName: 'SYNO.SDS.MSSQLBackup.Main',
    constructor: function () {
        this.callParent(arguments);
    }
});

Ext.define('SYNO.SDS.MSSQLBackup.Main', {
    extend: 'SYNO.SDS.AppWindow',
    constructor: function (cfg) {
        cfg = cfg || {};
        this.appInstance = cfg.appInstance;
        var config = Ext.apply({
            resizable: true,
            maximizable: true,
            minimizable: true,
            width: 1100,
            height: 680,
            minWidth: 780,
            minHeight: 480,
            layout: 'fit',
            help: 'SYNO.SDS._ThirdParty.App.MSSQLBackup',
            items: [
                new Ext.BoxComponent({
                    height: '100%',
                    html: '<iframe title="MSSQL Backup" src="/webman/3rdparty/MSSQLBackup/index.html?_ts=' + new Date().getTime() + '" frameborder="0" width="100%" height="100%" style="display:block;border:0;"></iframe>'
                })
            ]
        }, cfg);
        this.callParent([config]);
        this.onClickHelp = function () {
            var lang = 'rus';
            try {
                if (SYNO.SDS.Session && SYNO.SDS.Session.lang === 'enu') lang = 'enu';
            } catch (e) {}
            var win = new Ext.Window({
                title: 'Synology Microsoft SQL Backup & Restore',
                width: 920,
                height: 640,
                modal: true,
                layout: 'fit',
                html: '<iframe title="Справка" src="/webman/3rdparty/MSSQLBackup/help/' + lang + '/viewer.html" style="width:100%;height:100%;border:0;background:#fff;"></iframe>'
            });
            win.show();
        };
    }
});
